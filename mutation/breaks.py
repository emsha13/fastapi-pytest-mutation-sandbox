"""Every small break of a source file: one change that still parses and that a test should notice.

    compare      a < b        ->  a <= b           (and the other comparisons, `is`, `in`)
    logic        a and b      ->  a or b
    negation     not a        ->  a
    arithmetic   a + b        ->  a - b
    constant     5, True      ->  6, False
    call         f(x)         ->  pass             (a call made only for its effect)
    refusal      raise X      ->  pass
    condition    .where(a, b) ->  .where(b)        (a query that forgets one of its conditions)

A break is a span of bytes in the file and what goes in its place, so applying one never reformats
the rest.
"""
import ast

from pathlib import Path

COMPARISONS = {
    ast.Lt: ('<', '<='), ast.LtE: ('<=', '<'), ast.Gt: ('>', '>='), ast.GtE: ('>=', '>'),
    ast.Eq: ('==', '!='), ast.NotEq: ('!=', '=='), ast.Is: ('is', 'is not'), ast.IsNot: ('is not', 'is'),
    ast.In: ('in', 'not in'), ast.NotIn: ('not in', 'in'),
}
ARITHMETIC = {ast.Add: ('+', '-'), ast.Sub: ('-', '+'), ast.Mult: ('*', '/'), ast.Div: ('/', '*')}


class Source:
    def __init__(self, text: str):
        self.bytes = text.encode()
        self.tree = ast.parse(text)
        self.starts = [0]
        for line in self.bytes.splitlines(keepends=True):
            self.starts.append(self.starts[-1] + len(line))

        # The first line of the statement each node is in: a line in the middle of a statement may
        # have no code of its own, and coverage then knows only the statement's.
        self.statement = {}
        self._mark(self.tree, 1)

    def _mark(self, node, line: int) -> None:
        for child in ast.iter_child_nodes(node):
            own = child.lineno if isinstance(child, ast.stmt) else line
            self.statement[child] = own
            self._mark(child, own)

    def start(self, node) -> int:
        return self.starts[node.lineno - 1] + node.col_offset

    def end(self, node) -> int:
        return self.starts[node.end_lineno - 1] + node.end_col_offset

    def sign_between(self, left, right, sign: str) -> tuple[int, int] | None:
        """Where the operator stands between its two operands; None if a bracket or a comment
        makes that unclear."""
        a, b = self.end(left), self.start(right)
        gap = self.bytes[a:b].decode()
        if gap.strip(' \n()') != sign:
            return None
        at = a + self.bytes[a:b].index(sign.encode())
        return at, at + len(sign)


def _texts(node) -> bool:
    return isinstance(node, ast.JoinedStr) or isinstance(node, ast.Constant) and isinstance(node.value, str)


def _changes(source: Source):
    """(kind, node, start, end, replacement) of everything that can be broken."""
    for node in ast.walk(source.tree):
        match node:
            case ast.Compare():
                operands = [node.left, *node.comparators]
                for operator, left, right in zip(node.ops, operands, operands[1:]):
                    sign, other = COMPARISONS[type(operator)]
                    if span := source.sign_between(left, right, sign):
                        yield 'compare', left, *span, other
            case ast.BoolOp():
                sign, other = ('and', 'or') if isinstance(node.op, ast.And) else ('or', 'and')
                for left, right in zip(node.values, node.values[1:]):
                    if span := source.sign_between(left, right, sign):
                        yield 'logic', left, *span, other
            case ast.UnaryOp(op=ast.Not()):
                yield 'negation', node, source.start(node), source.start(node.operand), ''
            case ast.BinOp() if type(node.op) in ARITHMETIC and not (_texts(node.left) or _texts(node.right)):
                sign, other = ARITHMETIC[type(node.op)]
                if span := source.sign_between(node.left, node.right, sign):
                    yield 'arithmetic', node, *span, other
            case ast.Constant(value=bool()):
                yield 'constant', node, source.start(node), source.end(node), str(not node.value)
            case ast.Constant(value=int()):
                yield 'constant', node, source.start(node), source.end(node), str(node.value + 1)
            case ast.Expr(value=ast.Call() | ast.Await(value=ast.Call())):
                yield 'call', node, source.start(node), source.end(node), 'pass'
            case ast.Raise(exc=ast.expr()):
                yield 'refusal', node, source.start(node), source.end(node), 'pass'
            case ast.Call(func=ast.Attribute(attr='where')) if not node.keywords:
                if len(node.args) == 1:
                    yield 'condition', node.args[0], source.end(node.func.value), source.end(node), ''
                    continue
                for at, argument in enumerate(node.args):
                    # Together with the comma that parts it from its neighbour.
                    if at:
                        span = source.end(node.args[at - 1]), source.end(argument)
                    else:
                        span = source.start(argument), source.start(node.args[1])
                    yield 'condition', argument, *span, ''


def breaks_of(root: Path, path: str) -> list[dict]:
    source = Source((root / path).read_text())
    found = []
    for kind, node, start, end, after in _changes(source):
        broken = source.bytes[:start] + after.encode() + source.bytes[end:]
        try:
            ast.parse(broken)
        except SyntaxError:
            continue
        found.append({
            'id': f'{path}:{start}-{end}:{kind}', 'file': path, 'line': node.lineno,
            'statement': source.statement[node], 'kind': kind,
            'start': start, 'end': end, 'before': source.bytes[start:end].decode(), 'after': after,
        })
    return sorted(found, key=lambda one: (one['start'], one['end']))
