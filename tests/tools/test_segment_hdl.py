from nailong_agent_sdk.tools.requirement_support import segment

NL, BS = chr(10), chr(92)

VERILOG = NL.join(
    [
        "// counter that rolls over at 999",
        "module counter #(parameter W = 16) (",
        "  input  wire clk, // the clock",
        "  output reg [W-1:0] count",
        ");",
        "  /* rollover",
        "     at 999 */",
        "  always @(posedge clk) begin",
        "    if (count == 999) count <= 0;",
        '    else $display("a // not a comment");',
        "  end",
        "endmodule",
        "",
    ]
)


def atoms(path, text):
    return [(atom.atom_id, atom.text) for atom in segment(path, text.encode("utf-8"))]


def test_verilog_gives_one_atom_per_statement_and_block_line_and_drops_comments():
    found = atoms("rtl/counter.v", VERILOG)
    assert found == [
        ("L2", "module counter #(parameter W = 16) ( input  wire clk, output reg [W-1:0] count );"),
        ("L8", "always @(posedge clk) begin"),
        ("L9", "if (count == 999) count <= 0;"),
        ("L10", 'else $display("a // not a comment");'),
        ("L11", "end"),
        ("L12", "endmodule"),
    ]


def test_an_edit_below_keeps_the_names_of_the_atoms_above():
    edited = VERILOG.replace("count <= 0;", "count <= '0;")
    before, after = atoms("c.sv", VERILOG), atoms("c.sv", edited)
    assert [name for name, _ in before] == [name for name, _ in after]
    assert before[:2] == after[:2]


def test_vhdl_uses_its_own_comments():
    text = NL.join(
        [
            "-- a register",
            "entity reg is",
            "  port (clk : in std_logic); -- the clock",
            "end entity;",
        ]
    )
    assert atoms("reg.vhd", text) == [
        ("L2", "entity reg is"),
        ("L3", "port (clk : in std_logic);"),
        ("L4", "end entity;"),
    ]


def test_sdc_gives_one_atom_per_command_and_joins_continued_lines():
    text = NL.join(
        [
            "# clocks",
            "create_clock -name clk -period 10.0 " + BS,
            "    [get_ports clk]",
            "",
            "set_input_delay 2.0 -clock clk [all_inputs]",
        ]
    )
    assert atoms("constraints/top.sdc", text) == [
        ("L2", "create_clock -name clk -period 10.0 [get_ports clk]"),
        ("L5", "set_input_delay 2.0 -clock clk [all_inputs]"),
    ]


def test_other_text_is_still_cut_into_sentences():
    assert atoms("notes.md", "First point. Second point.") == [
        ("p1.1", "First point."),
        ("p1.2", "Second point."),
    ]
