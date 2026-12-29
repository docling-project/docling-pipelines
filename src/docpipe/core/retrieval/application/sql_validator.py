# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Checks a generated statement before it may run.

Everything that is not listed here is rejected, so a construct that ``sqlglot`` learns later stays out until
someone adds it.
"""

import string
from collections.abc import Collection, Iterator
from enum import StrEnum

from sqlglot import exp
from sqlglot.dialects.duckdb import DuckDB
from sqlglot.errors import ErrorLevel, SqlglotError, UnsupportedError
from sqlglot.parsers.duckdb import DuckDBParser
from sqlglot.tokens import TokenType

from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import SqlErrorCategory, ValidatedSql

_QUERY_STARTS = {TokenType.SELECT, TokenType.WITH, TokenType.L_PAREN}
_QUERY_NODES = {exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery}

_SYNTAX_NODES = {
    # Clauses
    *(exp.With, exp.CTE, exp.From, exp.Join, exp.TableAlias, exp.Where, exp.Group, exp.Having, exp.Qualify),
    *(exp.Order, exp.Ordered, exp.Limit, exp.Offset, exp.Distinct, exp.Exists),
    # Names, values and types
    *(exp.Identifier, exp.Star, exp.Alias, exp.Literal, exp.Boolean, exp.Null, exp.Paren, exp.Tuple),
    *(exp.Interval, exp.DataTypeParam),
    # Operators
    *(exp.Add, exp.Sub, exp.Mul, exp.Div, exp.IntDiv, exp.Mod, exp.Neg, exp.DPipe),
    *(exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.NullSafeEQ, exp.NullSafeNEQ, exp.Is, exp.In),
    *(exp.Between, exp.Like, exp.ILike, exp.Escape, exp.And, exp.Or, exp.Not),
    # Parts of aggregate and window calls
    *(exp.Filter, exp.WithinGroup, exp.IgnoreNulls, exp.Window, exp.WindowSpec),
}

_FUNCTIONS = {
    # Conditions and conversions
    *(exp.Case, exp.If, exp.Coalesce, exp.Nullif, exp.Greatest, exp.Least, exp.Cast, exp.TryCast),
    # Aggregates
    *(exp.Count, exp.CountIf, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.Median, exp.Mode, exp.ApproxDistinct),
    *(exp.Stddev, exp.StddevPop, exp.StddevSamp, exp.Variance, exp.VariancePop, exp.Corr),
    *(exp.PercentileCont, exp.PercentileDisc, exp.LogicalAnd, exp.LogicalOr, exp.ArgMax, exp.ArgMin),
    *(exp.AnyValue, exp.First, exp.Last, exp.GroupConcat, exp.ArrayAgg),
    # Window functions
    *(exp.RowNumber, exp.Rank, exp.DenseRank, exp.PercentRank, exp.CumeDist, exp.Ntile),
    *(exp.Lag, exp.Lead, exp.FirstValue, exp.LastValue),
    # Text. repeat, lpad and rpad stay out, because their caller chooses the size of the result.
    *(exp.Lower, exp.Upper, exp.Length, exp.Trim, exp.Substring, exp.Left, exp.Right, exp.Replace, exp.Reverse),
    *(exp.Concat, exp.ConcatWs, exp.Contains, exp.StartsWith, exp.EndsWith, exp.StrPosition, exp.SplitPart),
    *(exp.RegexpLike, exp.RegexpFullMatch, exp.RegexpExtract, exp.RegexpReplace),
    # Numbers
    *(exp.Abs, exp.Round, exp.Floor, exp.Ceil, exp.Trunc, exp.Sign, exp.Sqrt, exp.Pow, exp.Exp, exp.Ln, exp.Log),
    exp.IsNan,
    # Dates and times
    *(exp.CurrentDate, exp.CurrentTimestamp, exp.Date, exp.DateFromParts, exp.DateAdd, exp.DateDiff, exp.LastDay),
    *(exp.TimestampTrunc, exp.Extract, exp.Year, exp.Quarter, exp.Month, exp.Week, exp.Day),
    *(exp.DayOfWeek, exp.DayOfYear, exp.Dayname, exp.Monthname, exp.Hour, exp.Minute, exp.Second),
    *(exp.TimeToStr, exp.StrToTime, exp.TimeToUnix, exp.UnixToTime),
}

_ALLOWED_NODES = _QUERY_NODES | _SYNTAX_NODES | _FUNCTIONS

# DuckDB functions that sqlglot has no class for.
_FUNCTIONS_BY_NAME = {"age", "date_part", "mean", "now", "try_strptime"}

# DuckDB calls these without parentheses, even in quotes, when the table has no such column.
_FUNCTIONS_WITHOUT_PARENTHESES = {
    "current_catalog",
    "current_role",
    "current_schema",
    "current_user",
    "session_user",
    "user",
}

_ALLOWED_TYPES = {
    *exp.DataType.TEXT_TYPES,
    *exp.DataType.SIGNED_INTEGER_TYPES,
    *(exp.DType.BOOLEAN, exp.DType.FLOAT, exp.DType.DOUBLE, exp.DType.DECIMAL),
    *(exp.DType.DATE, exp.DType.TIME, exp.DType.TIMESTAMP, exp.DType.TIMESTAMPTZ, exp.DType.INTERVAL),
}

_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _fold(*, name: str) -> str:
    """Lower a name as DuckDB does. ``str.lower`` also turns the Kelvin sign into a k, which is another name there."""
    return name.translate(_ASCII_LOWER)


class SqlRule(StrEnum):
    """The rules a statement can break."""

    ONE_STATEMENT = "one_statement"
    SELECT_ONLY = "select_only"
    RECURSION = "recursion"
    QUALIFIED_NAME = "qualified_name"
    OTHER_TABLE = "other_table"
    SHADOWED_TABLE = "shadowed_table"
    TABLE_FUNCTION = "table_function"
    FUNCTION = "function"
    UNKNOWN_SYNTAX = "unknown_syntax"


class SqlRejectedError(SqlQueryError):
    """The statement breaks a rule."""

    def __init__(self, *, rule: SqlRule) -> None:
        super().__init__(category=SqlErrorCategory.REJECTED)
        self.rule = rule


class _StrictParser(DuckDBParser):
    """Rejects a statement that ``sqlglot`` cannot analyse, instead of keeping it as text and logging it."""

    def _warn_unsupported(self) -> None:
        raise SqlRejectedError(rule=SqlRule.SELECT_ONLY)


class SqlValidator:
    """Accepts one SELECT over the allowed tables."""

    @staticmethod
    def validate(*, sql: str, allowed_tables: Collection[str]) -> ValidatedSql:
        """Check a statement, and return it as written from the checked tree.

        Raises:
            SqlRejectedError: If the statement breaks a rule.
            SqlQueryError: If the text is not valid SQL.
        """
        allowed = frozenset(_fold(name=table) for table in allowed_tables)
        try:
            checked = SqlValidator._checked(sql=sql, allowed_tables=allowed)
            # sqlglot can write a quoted word back without its quotes, so the text that runs must pass as well.
            return ValidatedSql(
                text=checked.text, tables=SqlValidator._checked(sql=checked.text, allowed_tables=allowed).tables
            )
        except (UnsupportedError, RecursionError):
            raise SqlRejectedError(rule=SqlRule.UNKNOWN_SYNTAX) from None
        except SqlglotError:
            raise SqlQueryError(category=SqlErrorCategory.SYNTAX_ERROR) from None

    @staticmethod
    def _checked(*, sql: str, allowed_tables: frozenset[str]) -> ValidatedSql:
        """Check every node of a statement and write the statement from its tree."""
        tree = SqlValidator._parse(sql=sql)
        names = set()
        for node in tree.walk():
            rule = SqlValidator._broken_rule(node=node, allowed_tables=allowed_tables)
            if rule is not None:
                raise SqlRejectedError(rule=rule)
            if isinstance(node, exp.Table):
                names.add(_fold(name=node.name))
        text = tree.sql(dialect=DuckDB, comments=False, unsupported_level=ErrorLevel.RAISE)
        # No CTE has the name of an allowed table, so the other names are CTEs.
        return ValidatedSql(text=text, tables=allowed_tables & names)

    @staticmethod
    def _parse(*, sql: str) -> exp.Expr:
        """Return the tree of the only statement, which must be a query."""
        dialect = DuckDB()
        tokens = dialect.tokenize(sql)
        if not tokens or tokens[0].token_type not in _QUERY_STARTS:
            raise SqlRejectedError(rule=SqlRule.SELECT_ONLY)
        statements = _StrictParser(dialect=dialect).parse(tokens, sql)
        if len(statements) != 1:
            raise SqlRejectedError(rule=SqlRule.ONE_STATEMENT)
        [tree] = statements
        if tree is None or type(tree) not in _QUERY_NODES or tree.args.get("into"):
            raise SqlRejectedError(rule=SqlRule.SELECT_ONLY)
        return tree

    @staticmethod
    def _broken_rule(*, node: exp.Expr, allowed_tables: frozenset[str]) -> SqlRule | None:
        """Return the rule that a node breaks by itself; its children are checked on their own."""
        if isinstance(node, exp.Table):
            return SqlValidator._broken_table_rule(table=node, allowed_tables=allowed_tables)
        if isinstance(node, exp.With) and node.args.get("recursive"):
            return SqlRule.RECURSION
        if isinstance(node, exp.CTE) and _fold(name=node.alias) in allowed_tables:
            return SqlRule.SHADOWED_TABLE

        if isinstance(node, exp.Column):
            if node.args.get("db"):
                return SqlRule.QUALIFIED_NAME
            is_function = not node.table and node.name.lower() in _FUNCTIONS_WITHOUT_PARENTHESES
            return SqlRule.FUNCTION if is_function else None
        if isinstance(node, exp.Anonymous):
            return None if node.name.lower() in _FUNCTIONS_BY_NAME else SqlRule.FUNCTION
        if isinstance(node, exp.DataType):
            return None if node.this in _ALLOWED_TYPES else SqlRule.UNKNOWN_SYNTAX
        # A unit such as DAY. It is written without quotes, so anything but a word could smuggle in more SQL.
        if isinstance(node, exp.Var):
            return None if node.name.isidentifier() else SqlRule.UNKNOWN_SYNTAX

        # The exact type counts: a subclass may add behaviour that nobody has reviewed.
        if type(node) in _ALLOWED_NODES:
            return None
        return SqlRule.FUNCTION if isinstance(node, exp.Func) else SqlRule.UNKNOWN_SYNTAX

    @staticmethod
    def _broken_table_rule(*, table: exp.Table, allowed_tables: frozenset[str]) -> SqlRule | None:
        """Allow the given tables and the CTEs that DuckDB would find under this name."""
        if table.args.get("db") or table.args.get("catalog"):
            return SqlRule.QUALIFIED_NAME
        if not isinstance(table.this, exp.Identifier):
            return SqlRule.TABLE_FUNCTION
        name = _fold(name=table.name)
        if name in allowed_tables or name in SqlValidator._visible_ctes(table=table):
            return None
        return SqlRule.OTHER_TABLE

    @staticmethod
    def _visible_ctes(*, table: exp.Table) -> Iterator[str]:
        """Yield the CTE names in scope.

        Outside its scope a CTE's name means a real table. In ``WITH x AS (SELECT * FROM x)`` the inner ``x`` is one,
        so inside a WITH clause only the CTEs before the current one count.
        """
        node: exp.Expr = table
        while (parent := node.parent) is not None:
            if isinstance(parent, exp.With):
                for cte in parent.expressions:
                    if cte is node:
                        break
                    yield _fold(name=cte.alias)
            elif not isinstance(node, exp.With) and (with_clause := parent.args.get("with_")):
                for cte in with_clause.expressions:
                    yield _fold(name=cte.alias)
            node = parent
