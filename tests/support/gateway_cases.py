import threading

from nailong_agent_sdk.agent.evidence_profile import (
    EvidenceProfile,
    EvidenceSettings,
    ModelGatewaySettings,
    verify_local_run,
)
from nailong_agent_sdk.agent.run_checkpointer import run_origin
from nailong_agent_sdk.observability.ed25519 import Ed25519Signer
from nailong_agent_sdk.observability.model_gateway import GatewayLedger, ModelGateway, Upstream
from nailong_agent_sdk.starter import Agent, anthropic_messages, openai_chat, tool
from tests.support.agents import arun

CLIENT, READ, REAL_KEY = "client-token-aaaa", "read-token-bbbb", "sk-the-real-provider-key"


@tool
def echo(text: str) -> str:
    """Return the text."""
    return text


class World:
    """An agent, a gateway and a provider that really talk to each other over HTTP."""

    def __init__(self, tmp_path, provider, *, key_header="authorization", keep_bodies=True):
        self.provider = provider
        self.root = tmp_path / "run"
        self.signer = Ed25519Signer.generate("model-gateway")
        self.ledger = GatewayLedger(tmp_path / "gateway", self.signer, keep_bodies=keep_bodies)
        self.gateway = ModelGateway(
            self.ledger,
            Upstream(provider.url, REAL_KEY, key_header),
            client_token=CLIENT,
            read_token=READ,
        )
        threading.Thread(target=self.gateway.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.gateway.port}"
        self.origin = run_origin(self.root)
        public, token = tmp_path / "gateway.pub", tmp_path / "gateway.read"
        public.write_text(self.signer.public_key_hex, encoding="utf-8")
        token.write_text(READ, encoding="utf-8")
        self.settings = ModelGatewaySettings(
            url=self.url, read_token_file=token, public_key_file=public
        )
        self.agents = []

    def profile(self, **fields):
        gateway = self.settings.model_copy(update=fields.pop("gateway", {}))
        return EvidenceProfile(
            EvidenceSettings(
                model_gateway=gateway,
                require_recorder=False,
                keep_local_checkpoints=True,
                **fields,
            )
        )

    def setup(self, protocol="chat", model="model-a", origin=...):
        labelled = self.origin if origin is ... else origin
        if protocol == "messages":
            return anthropic_messages(
                api_key=CLIENT,
                model=model,
                base_url=self.url,
                allow_insecure_http=True,
                gateway_origin=labelled,
            )
        return openai_chat(
            base_url=self.url,
            api_key=CLIENT,
            model=model,
            allow_insecure_http=True,
            gateway_origin=labelled,
        )

    def agent(self, protocol="chat", *, stream=False, **options):
        subject = Agent(
            model=options.pop("model", None) or self.setup(protocol),
            instructions="Answer.",
            tools=[echo],
            workspace=self.root,
            evidence=self.profile(),
            on_stream=(lambda event: None) if stream else None,
            **options,
        )
        self.agents.append(subject)
        return subject

    def run(self, protocol="chat", **options):
        answer = arun(self.agent(protocol, **options).run("Say hi"))
        return answer, answer.result.task_id

    def finding(self, run_id, **fields):
        report = verify_local_run(self.agents[-1].services, run_id, self.profile(**fields))
        return {item.check: item for item in report.findings}.get("model-calls")

    def close(self):
        for agent in self.agents:
            agent.close()
        self.gateway.shutdown()
        self.gateway.server_close()
        self.provider.stop()
