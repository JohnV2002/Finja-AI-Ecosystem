"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  error_contract/rules.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.6.0
  Description:
    Per-language rule table: swallowed errors, raw output, generic throws.

  New in v1.6.0:
    • Regexes are linear: no nested or overlapping quantifiers
    • Python, JavaScript/TypeScript, Java, Kotlin and C# rules in one table
    • Languages without rules are named, never reported as clean

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LANGUAGES: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "javascript": (".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs"),
    "java": (".java",),
    "kotlin": (".kt", ".kts"),
    "csharp": (".cs",),
}

# Source languages the engine sees but has no rules for yet: reported, never "clean".
UNCHECKED: dict[str, str] = {
    ".go": "Go", ".rs": "Rust", ".gd": "GDScript", ".lua": "Lua", ".swift": "Swift",
    ".dart": "Dart", ".rb": "Ruby", ".php": "PHP", ".scala": "Scala", ".c": "C",
    ".cc": "C++", ".cpp": "C++", ".h": "C/C++", ".hpp": "C++", ".ps1": "PowerShell",
    ".psm1": "PowerShell", ".sh": "Shell",
}


def language_of(suffix: str) -> str:
    suffix = suffix.lower()
    for language, suffixes in LANGUAGES.items():
        if suffix in suffixes:
            return language
    return ""


@dataclass(frozen=True)
class Rule:
    name: str
    severity: str
    message: str
    suggestion: str


SWALLOWED = Rule("swallowed_exception", "critical", "Error is caught and dropped - it disappears",
                 "Handle it with a dedicated {prefix}-xxx code, log it with the code, or re-raise.")
BARE_EXCEPT = Rule("bare_except", "critical", "bare 'except:' also catches KeyboardInterrupt and SystemExit",
                   "Catch the concrete error, or 'except Exception as err' and raise a {prefix}-xxx error.")
EMPTY_CATCH = Rule("empty_catch", "critical", "Empty catch block - the error disappears",
                   "Handle it with a {prefix}-xxx error, log it with the code, or rethrow.")
PROMISE_SWALLOW = Rule("swallowed_promise", "high", "Promise .catch() drops the error",
                       "Pass the error to the project error helper with a {prefix}-xxx code, or rethrow.")
EXCEPT_PRINT = Rule("except_print", "high", "Caught error is only printed - no structured code",
                    "Wrap it as a {prefix}-xxx error and send it to the logger or inbox.")
TRACEBACK_PRINT = Rule("traceback_print", "high", "Stack trace printed instead of a structured error",
                       "Raise or log a {prefix}-xxx error; keep traces in the logger, not stdout.")
BROAD_UNSTRUCTURED = Rule("broad_except_unstructured", "medium",
                          "Broad catch neither re-raises nor passes the error on",
                          "Map known cases to dedicated codes; last resort UnexpectedError -> {prefix}-999.")
GENERIC_RAISE = Rule("generic_raise", "medium", "Generic exception without an error code",
                     "Raise a dedicated {prefix}-xxx class (error-contract create) instead.")
RAW_PRINT = Rule("raw_print", "medium", "Raw console output - structured error or logger preferred",
                 "Use the project logger; errors carry a {prefix}-xxx code.")
RAW_PRINT_ERROR = Rule("raw_print", "high", "Error printed to the console - no structured code",
                       "Raise or log a {prefix}-xxx error instead of printing it.")
CONSOLE = Rule("console_log", "medium", "console.* output - structured project error preferred",
               "Use the project error helper with {prefix}-xxx codes.")
CONSOLE_ERROR = Rule("console_log", "high", "Error printed with console.* - no structured code",
                     "Use the project error helper with {prefix}-xxx codes.")
UNEXPECTED_999 = Rule("unexpected_999", "info", "UnexpectedError ({prefix}-999) - fine as last resort",
                      "If this path is common, give it a dedicated code.")

ERROR_NAME = r"(?:e|ex|exc|err|error|exception|t|throwable|cause)"

# --- Python ------------------------------------------------------------------
# Linear on purpose: the "as name" part is split off in Python, not by backtracking.
PY_EXCEPT = re.compile(r"^(?P<indent>\s*)except\b(?P<head>[^:#]*):(?P<rest>.*)$")
PY_EXCEPT_AS = re.compile(r"\s+as\s+\w+\s*$")
PY_BROAD = re.compile(r"\b(?:Base)?Exception\b")
PY_DROP = re.compile(r"^(?:pass|\.\.\.|continue)\s*(?:#.*)?$")
PY_SUPPRESS = re.compile(r"\bsuppress\s*\(\s*(?:[\w.]*,\s*)*(?:Base)?Exception\b")
PY_PRINT = re.compile(r"(?<![\w.])print\s*\(")
PY_PRINT_ERROR = re.compile(rf"(?<![\w.])print\s*\(.*\b{ERROR_NAME}\b", re.IGNORECASE)
PY_TRACEBACK = re.compile(r"\btraceback\.print_(?:exc|exception)\s*\(")
PY_GENERIC_RAISE = re.compile(r"\braise\s+(?:Exception|BaseException|RuntimeError)\s*\(")
PY_UNEXPECTED = re.compile(r"\bUnexpectedError\s*\(")
PY_HANDLED = re.compile(
    r"\braise\b|\b[A-Z]\w*Error\s*\(|for_dashboard|for_event|\.exception\s*\(|exc_info\s*=\s*True"
    r"|\.code\b|\b[A-Z][A-Z0-9]+-\d{3,4}\b"
)
PY_CLEANUP = re.compile(r"\b(?:close|unlink|remove|cleanup|release|disconnect|rollback|shutdown)\b", re.I)

# --- brace languages (JS/TS, Java, Kotlin, C#) -------------------------------
# Comments are stripped from a catch body before it is judged empty (no nested quantifiers).
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
CATCH_HEAD = re.compile(r"\bcatch\b\s*(?:\((?P<params>[^()]*)\))?\s*\{")
JS_PROMISE_SWALLOW = re.compile(
    r"\.catch\s*\(\s*(?:\(\s*(?:\w+\s*)?\)|\w+)\s*=>\s*(?:\{\s*\}|null|undefined|void\s+0|false|\[\s*\])\s*\)"
    r"|\.catch\s*\(\s*function\b\s*(?:\w+\s*)?\([^)]*\)\s*\{\s*\}\s*\)"
)
JS_CONSOLE = re.compile(r"\bconsole\.(?:log|error|warn|debug|info)\s*\(")
JS_CONSOLE_ERROR = re.compile(rf"\bconsole\.(?:log|error|warn)\s*\(.*\b{ERROR_NAME}\b", re.IGNORECASE)
JS_GENERIC_THROW = re.compile(r"\bthrow\s+(?:new\s+)?Error\s*\(")

JAVA_PRINT = re.compile(r"\bSystem\.(?:out|err)\.print(?:ln|f)?\s*\(")
KOTLIN_PRINT = re.compile(r"(?<![\w.])print(?:ln)?\s*\(")
CSHARP_PRINT = re.compile(r"\bConsole\.(?:Error\.)?Write(?:Line)?\s*\(")
STACK_TRACE = re.compile(r"\.printStackTrace\s*\(")
JVM_GENERIC_THROW = re.compile(r"\bthrow\s+(?:new\s+)?(?:Exception|RuntimeException|Throwable)\s*\(")
CSHARP_GENERIC_THROW = re.compile(r"\bthrow\s+new\s+(?:System\.)?(?:Exception|ApplicationException)\s*\(")
BROAD_TYPES = re.compile(r"\b(?:Exception|Throwable|RuntimeException|System\.Exception)\b")
BRACE_HANDLED = re.compile(r"\bthrow\b|\b[A-Z]\w*(?:Error|Exception)\s*\(")

PRINT_BY_LANGUAGE = {"java": JAVA_PRINT, "kotlin": KOTLIN_PRINT, "csharp": CSHARP_PRINT}
GENERIC_THROW_BY_LANGUAGE = {"javascript": JS_GENERIC_THROW, "java": JVM_GENERIC_THROW,
                             "kotlin": JVM_GENERIC_THROW, "csharp": CSHARP_GENERIC_THROW}

# Inline exception, any comment syntax: "error-contract: allow <rule> <reason>"
ALLOW_RE = re.compile(r"error-contract:\s*allow\s+(?P<rule>[a-z_]+)\s+(?P<reason>\S.{2,})")

# Coded error classes outside Python: "class X ... { ... CODE_NUM = 100" (Java, Kotlin, C#, JS/TS)
SOURCE_CODE_CLASS = re.compile(
    r"\bclass\s+(?P<name>[A-Z]\w*)[^{;]*\{[^{}]*?\b(?:CODE_NUM|codeNum|code_num|CodeNum)\b"
    r"\s*(?::\s*\w+\s*)?=\s*(?P<num>\d{3,5})\b"
)
