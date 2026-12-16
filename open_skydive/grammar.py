"""Separate recovery grammars. A GUI repair can never produce a shell action."""

GUI_GRAMMAR = r"""
root ::= (action close (gap action close){0,5} | finish close) [ \n]*
gap ::= "\n" "\n"? "<tool_call>" "\n"?
close ::= "}}" "\n"? "</tool_call>"
start ::= "{\"name\":" sp "\"computer_use\"," sp "\"arguments\":" sp "{\"action\":" sp
sp ::= " "?
action ::= start (point | drag | type | keys | wait | scroll | "\"screenshot\"")
point ::= ("\"click\"" | "\"double_click\"" | "\"triple_click\"" | "\"move\"") coord ("," sp "\"button\":" sp ("\"left\"" | "\"right\"" | "\"middle\""))?
coord ::= "," sp "\"coordinate\":" sp xy
xy ::= "[" num "," sp num "]"
num ::= "0" | [1-9] [0-9]{0,2}
type ::= "\"type\"," sp "\"text\":" sp string
keys ::= "\"keypress\"," sp "\"keys\":" sp "[" string ("," sp string){0,4} "]"
wait ::= "\"wait\"" ("," sp "\"time\":" sp [0-5] ("." [0-9])?)?
drag ::= "\"drag\"," sp "\"start\":" sp xy "," sp "\"end\":" sp xy
scroll ::= "\"scroll\"" coord? ("," sp "\"scroll_x\":" sp "-"? num)? "," sp "\"scroll_y\":" sp "-"? num
finish ::= start "\"terminate\"," sp "\"status\":" sp ("\"success\"" | "\"failure\"") ("," sp "\"msg_to_user\":" sp string)?
string ::= "\"" ([^"\\\x00-\x1f] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4}))* "\""
""".strip()

# Only used for an explicitly named, single bash call. Never fall back to a
# shell when the requested tool is missing, ambiguous, or computer_use.
BASH_GRAMMAR = r"""
root ::= "{\"name\":" sp "\"bash\"," sp "\"arguments\":" sp "{\"command\":" sp string "}}" "\n"? "</tool_call>" [ \n]*
sp ::= " "?
string ::= "\"" ([^"\\\x00-\x1f] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4}))* "\""
""".strip()

# Last resort after two failed proposals. Generate a new action description
# and a new batch from scratch. Never convert a GUI proposal into a command.
_FRESH = r"""root ::= [^\r\n<]+ "\n" "\n"? "<tool_call>" "\n"? """
FRESH_GUI = _FRESH + "gui\n" + GUI_GRAMMAR.replace("root ::=", "gui ::=", 1)
FRESH_FILE = (
    _FRESH
    + "(gui | shell)\n"
    + GUI_GRAMMAR.replace("root ::=", "gui ::=", 1)
    + "\n"
    + BASH_GRAMMAR.splitlines()[0].replace("root ::=", "shell ::=", 1)
)
