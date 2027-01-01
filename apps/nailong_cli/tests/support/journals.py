from nailong_cli.journal import Journal

PLAN = "steps of a plan"


def write_as_the_program(path, what, events):
    """Put these events in a journal as if the program had written them one after the other."""

    path.unlink(missing_ok=True)
    journal = Journal(path, what)
    journal.moved_here()
    for event in events:
        journal.append({key: value for key, value in event.items() if key != "seal"})
    return journal
