"""Programming languages, from assembly to Python: what to install, how to build and how to run.

Code runs inside a machine, never on this computer. ``DEVELOPER`` is a machine file that has them all.
"""

import base64
import re
import shlex
from typing import NamedTuple

MAX_SOURCE = 65536


class LanguageError(ValueError):
    pass


class Language(NamedTuple):
    title: str
    group: str
    file: str
    packages: str  # Debian's names
    run: str  # shell; the file is in the current folder
    sample: str
    build: str = ""


LOW, SYSTEM, FUNCTIONAL, SCRIPT, SCIENCE, CLASSIC = (
    "Close to the machine",
    "Systems and applications",
    "Functional and logic",
    "Scripting and web",
    "Science and data",
    "Classic",
)

LANGUAGES = {
    "c": Language(
        "C",
        LOW,
        "main.c",
        "gcc libc6-dev",
        "./main",
        '#include <stdio.h>\n\nint main(void) {\n    printf("Hello from C, %zu-bit\\n", sizeof(void *) * 8);\n    return 0;\n}\n',
        "cc -std=c17 -O2 -Wall -Wextra main.c -o main -lm",
    ),
    "cpp": Language(
        "C++",
        LOW,
        "main.cpp",
        "g++",
        "./main",
        "#include <algorithm>\n#include <iostream>\n#include <vector>\n\nint main() {\n    std::vector numbers{3, 1, 2};\n    std::ranges::sort(numbers);\n    for (int number : numbers) std::cout << number << ' ';\n    std::cout << \"from C++\\n\";\n}\n",
        "c++ -std=c++23 -O2 -Wall -Wextra main.cpp -o main",
    ),
    "asm": Language(
        "Assembly",
        LOW,
        "main.S",
        "gcc libc6-dev",
        "./main",
        '#include <sys/syscall.h>\n\n.section .rodata\ntext: .ascii "Hello from assembly\\n"\n.equ size, . - text\n\n.section .text\n.global _start\n_start:\n#if defined(__x86_64__)\n    mov $SYS_write, %eax\n    mov $1, %edi\n    lea text(%rip), %rsi\n    mov $size, %edx\n    syscall\n    mov $SYS_exit, %eax\n    xor %edi, %edi\n    syscall\n#else\n    mov x0, #1\n    adr x1, text\n    mov x2, #size\n    mov x8, #SYS_write\n    svc #0\n    mov x0, #0\n    mov x8, #SYS_exit\n    svc #0\n#endif\n',
        "cc -nostdlib -static main.S -o main",
    ),
    "rust": Language(
        "Rust",
        LOW,
        "main.rs",
        "rustc",
        "./main",
        'fn main() {\n    let total: u64 = (1..=10).map(|n| n * n).sum();\n    println!("Hello from Rust, {total}");\n}\n',
        "rustc --edition 2021 -O main.rs",
    ),
    "wat": Language(
        "WebAssembly text",
        LOW,
        "main.wat",
        "wabt",
        "wasm-interp main.wasm --run-all-exports",
        '(module\n  (func (export "answer") (result i32)\n    i32.const 6\n    i32.const 7\n    i32.mul))\n',
        "wat2wasm main.wat -o main.wasm",
    ),
    "forth": Language(
        "Forth",
        LOW,
        "main.fs",
        "pforth",
        "pforth -q main.fs",
        ': square dup * ;\n: main ." Hello from Forth, " 7 square . cr ;\nmain\n',
    ),
    "go": Language(
        "Go",
        SYSTEM,
        "main.go",
        "golang-go",
        "./main",
        'package main\n\nimport "fmt"\n\nfunc main() {\n\tanswers := make(chan int)\n\tgo func() { answers <- 6 * 7 }()\n\tfmt.Println("Hello from Go,", <-answers)\n}\n',
        "GOCACHE=$PWD/.cache go build -o main main.go",
    ),
    "d": Language(
        "D",
        SYSTEM,
        "main.d",
        "gdc",
        "./main",
        'import std.stdio, std.algorithm;\n\nvoid main() {\n    writeln("Hello from D, ", [1, 2, 3].map!(n => n * n).sum);\n}\n',
        "gdc -O2 main.d -o main",
    ),
    "crystal": Language(
        "Crystal",
        SYSTEM,
        "main.cr",
        "crystal",
        "./main",
        'squares = (1..5).map { |n| n * n }\nputs "Hello from Crystal, #{squares.sum}"\n',
        "CRYSTAL_CACHE_DIR=$PWD/.cache crystal build --no-color main.cr -o main",
    ),
    "swift": Language(
        "Swift",
        SYSTEM,
        "main.swift",
        "swiftlang",
        "./main",
        'let squares = (1...5).map { $0 * $0 }\nprint("Hello from Swift, \\(squares.reduce(0, +))")\n',
        "swiftc -O main.swift -o main",
    ),
    "vala": Language(
        "Vala",
        SYSTEM,
        "main.vala",
        "valac libglib2.0-dev gcc",
        "./main",
        'void main() {\n    print("Hello from Vala, %d\\n", 6 * 7);\n}\n',
        "valac -o main main.vala",
    ),
    "java": Language(
        "Java",
        SYSTEM,
        "Main.java",
        "default-jdk-headless",
        "java Main.java",
        'import java.util.stream.IntStream;\n\nclass Main {\n    public static void main(String[] words) {\n        System.out.println("Hello from Java, " + IntStream.rangeClosed(1, 4).sum());\n    }\n}\n',
    ),
    "csharp": Language(
        "C#",
        SYSTEM,
        "main.cs",
        "mono-mcs mono-runtime",
        "mono main.exe",
        'using System;\nusing System.Linq;\n\nclass Program {\n    static void Main() {\n        Console.WriteLine("Hello from C#, " + Enumerable.Range(1, 4).Sum());\n    }\n}\n',
        "mcs main.cs",
    ),
    "ada": Language(
        "Ada",
        SYSTEM,
        "main.adb",
        "gnat",
        "./main",
        'with Ada.Text_IO;\n\nprocedure Main is\nbegin\n   Ada.Text_IO.Put_Line ("Hello from Ada");\nend Main;\n',
        "gnatmake -q main.adb",
    ),
    "objc": Language(
        "Objective-C",
        SYSTEM,
        "main.m",
        "gobjc",
        "./main",
        '#import <objc/Object.h>\n#include <stdio.h>\n\n@interface Greeter : Object\n+ (void)greet;\n@end\n@implementation Greeter\n+ (void)greet { puts("Hello from Objective-C"); }\n@end\n\nint main(void) {\n    [Greeter greet];\n    return 0;\n}\n',
        "gcc main.m -o main -lobjc",
    ),
    "commonlisp": Language(
        "Common Lisp",
        FUNCTIONAL,
        "main.lisp",
        "sbcl",
        "sbcl --script main.lisp",
        '(defun fib (n)\n  (loop repeat n for a = 0 then b and b = 1 then (+ a b) finally (return a)))\n\n(format t "Hello from Common Lisp, ~{~a~^ ~}~%"\n        (loop for n from 1 to 10 collect (fib n)))\n',
    ),
    "scheme": Language(
        "Scheme",
        FUNCTIONAL,
        "main.scm",
        "guile-3.0",
        "guile --no-auto-compile main.scm",
        '(define (square n) (* n n))\n(display "Hello from Scheme, ")\n(display (map square (list 1 2 3)))\n(newline)\n',
    ),
    "racket": Language(
        "Racket",
        FUNCTIONAL,
        "main.rkt",
        "racket",
        "racket main.rkt",
        '#lang racket/base\n(for ([word (list "Hello" "from" "Racket")])\n  (printf "~a " word))\n(newline)\n',
    ),
    "elisp": Language(
        "Emacs Lisp",
        FUNCTIONAL,
        "main.el",
        "emacs-nox",
        "emacs --batch --quick --script main.el",
        '(message "Hello from Emacs Lisp, %S" (mapcar (lambda (n) (* n n)) (list 1 2 3)))\n',
    ),
    "clojure": Language(
        "Clojure",
        FUNCTIONAL,
        "main.clj",
        "clojure default-jdk-headless",
        "clojure main.clj",
        '(println "Hello from Clojure," (reduce + (map #(* % %) (range 5))))\n',
    ),
    "haskell": Language(
        "Haskell",
        FUNCTIONAL,
        "main.hs",
        "ghc",
        "./main",
        'main :: IO ()\nmain = putStrLn ("Hello from Haskell, " ++ show (take 8 primes))\n  where primes = sieve [2 ..]\n        sieve (p : rest) = p : sieve [n | n <- rest, n `mod` p /= 0]\n        sieve [] = []\n',
        "ghc -v0 -O main.hs",
    ),
    "ocaml": Language(
        "OCaml",
        FUNCTIONAL,
        "main.ml",
        "ocaml-nox",
        "ocaml main.ml",
        'let () =\n  let total = List.fold_left ( + ) 0 [ 1; 2; 3 ] in\n  Printf.printf "Hello from OCaml, %d\\n" total\n',
    ),
    "erlang": Language(
        "Erlang",
        FUNCTIONAL,
        "main.erl",
        "erlang-base",
        "escript main.erl",
        '#!/usr/bin/env escript\nmain(_) ->\n    Me = self(),\n    spawn(fun() -> Me ! 6 * 7 end),\n    receive Answer -> io:format("Hello from Erlang, ~p~n", [Answer]) end.\n',
    ),
    "elixir": Language(
        "Elixir",
        FUNCTIONAL,
        "main.exs",
        "elixir",
        "elixir main.exs",
        '1..5 |> Enum.map(&(&1 * &1)) |> Enum.sum() |> then(&IO.puts("Hello from Elixir, #{&1}"))\n',
    ),
    "prolog": Language(
        "Prolog",
        FUNCTIONAL,
        "main.pl",
        "swi-prolog-core",
        "swipl -q -g main -t halt main.pl",
        'parent(ada, byron).\nparent(byron, noel).\ngrandparent(X, Z) :- parent(X, Y), parent(Y, Z).\nmain :- grandparent(ada, Who), format("Hello from Prolog, ~w~n", [Who]).\n',
    ),
    "python": Language(
        "Python",
        SCRIPT,
        "main.py",
        "python3",
        "python3 -u main.py",
        'squares = [n * n for n in range(1, 6)]\nprint("Hello from Python,", squares)\n',
    ),
    "javascript": Language(
        "JavaScript",
        SCRIPT,
        "main.mjs",
        "nodejs",
        "node main.mjs",
        "const answer = await Promise.resolve(6 * 7).catch(() => 0);\nconsole.log(`Hello from JavaScript, ${answer}`);\n",
    ),
    "typescript": Language(
        "TypeScript",
        SCRIPT,
        "main.ts",
        "node-typescript nodejs",
        "node main.js",
        'const greet = (who: string): string => `Hello from ${who}`;\nconsole.log(greet("TypeScript"));\n',
        "tsc --target es2022 --lib es2022,dom --strict main.ts",
    ),
    "ruby": Language(
        "Ruby", SCRIPT, "main.rb", "ruby", "ruby main.rb", 'puts "Hello from Ruby, #{(1..5).sum { |n| n * n }}"\n'
    ),
    "perl": Language(
        "Perl",
        SCRIPT,
        "main.pl",
        "perl",
        "perl -w main.pl",
        'use strict;\nprint "Hello from Perl, ", join(" ", map { $_ ** 2 } 1 .. 5), "\\n";\n',
    ),
    "php": Language(
        "PHP",
        SCRIPT,
        "main.php",
        "php-cli",
        "php main.php",
        '<?php\necho "Hello from PHP, ", array_sum(array_map(fn($n) => $n ** 2, range(1, 5))), PHP_EOL;\n',
    ),
    "lua": Language(
        "Lua",
        SCRIPT,
        "main.lua",
        "lua5.4",
        "lua5.4 main.lua",
        'local total = 0\nfor n = 1, 5 do total = total + n * n end\nprint("Hello from Lua, " .. total)\n',
    ),
    "tcl": Language("Tcl", SCRIPT, "main.tcl", "tcl", "tclsh main.tcl", 'puts "Hello from Tcl, [expr {6 * 7}]"\n'),
    "bash": Language(
        "Bash",
        SCRIPT,
        "main.sh",
        "bash",
        "bash main.sh",
        'total=0\nfor n in {1..5}; do ((total += n * n)); done\necho "Hello from Bash, $total"\n',
    ),
    "awk": Language(
        "AWK",
        SCRIPT,
        "main.awk",
        "gawk",
        "gawk -f main.awk",
        'BEGIN { for (n = 1; n <= 5; n++) total += n * n; print "Hello from AWK, " total }\n',
    ),
    "sql": Language(
        "SQL",
        SCIENCE,
        "main.sql",
        "sqlite3",
        "sqlite3 -box :memory: '.read main.sql'",
        "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i + 1 FROM n WHERE i < 5)\nSELECT 'Hello from SQL' AS greeting, sum(i * i) AS total FROM n;\n",
    ),
    "r": Language(
        "R",
        SCIENCE,
        "main.R",
        "r-base-core",
        "Rscript main.R",
        'set.seed(1)\nx <- rnorm(1000)\ncat("Hello from R, mean", round(mean(x), 3), "\\n")\n',
    ),
    "octave": Language(
        "Octave and MATLAB",
        SCIENCE,
        "main.m",
        "octave",
        "octave-cli -q main.m",
        'A = [2 1; 1 3];\nprintf("Hello from Octave, %.3f %.3f\\n", eig(A));\n',
    ),
    "fortran": Language(
        "Fortran",
        SCIENCE,
        "main.f90",
        "gfortran",
        "./main",
        'program main\n  implicit none\n  integer :: n\n  print "(a, i0)", "Hello from Fortran, ", sum([(n * n, n = 1, 5)])\nend program main\n',
        "gfortran -O2 -Wall main.f90 -o main",
    ),
    "pascal": Language(
        "Pascal",
        CLASSIC,
        "main.pas",
        "fp-compiler",
        "./main",
        "program Main;\nbegin\n  WriteLn('Hello from Pascal, ', 6 * 7);\nend.\n",
        "fpc -v0 -l- main.pas",
    ),
    "cobol": Language(
        "COBOL",
        CLASSIC,
        "main.cob",
        "gnucobol",
        "./main",
        '       IDENTIFICATION DIVISION.\n       PROGRAM-ID. MAIN.\n       PROCEDURE DIVISION.\n           DISPLAY "Hello from COBOL".\n           STOP RUN.\n',
        "cobc -x main.cob",
    ),
    "algol68": Language(
        "ALGOL 68",
        CLASSIC,
        "main.a68",
        "algol68g",
        "a68g main.a68",
        'BEGIN\n  INT total := 0;\n  FOR n TO 5 DO total +:= n * n OD;\n  print (("Hello from ALGOL 68, ", whole (total, 0), new line))\nEND\n',
    ),
    "basic": Language(
        "BASIC",
        CLASSIC,
        "main.bas",
        "bwbasic",
        "bwbasic main.bas 2>/dev/null | sed 1,/Volkoff/d | tail -n +2",
        '10 LET T = 0\n20 FOR N = 1 TO 5\n30 LET T = T + N * N\n40 NEXT N\n50 PRINT "Hello from BASIC,"; T\n60 QUIT\n',
    ),
}
TOOLS = "build-essential cmake ninja-build pkg-config gdb valgrind strace git curl ca-certificates vim nano tmux htop jq python3-venv python3-pip"


def catalogue():
    return {
        name: {
            "title": item.title,
            "group": item.group,
            "file": item.file,
            "sample": item.sample,
            "packages": item.packages,
        }
        for name, item in LANGUAGES.items()
    }


def developer(name="dev", chosen=None):
    """A machine file with the chosen languages, or with all of them."""
    unknown = sorted(set(chosen or ()) - set(LANGUAGES))
    if unknown:
        raise LanguageError(f"unknown languages: {', '.join(unknown)}")
    packages = sorted(
        {p for key in (chosen or LANGUAGES) for p in LANGUAGES[key].packages.split()} | set(TOOLS.split())
    )
    size = 24 if not chosen or len(chosen) > 12 else 12
    return {"name": name, "os": "debian", "memory_mib": 2048, "cpus": 2, "disk_gib": size, "packages": packages}


def tools():
    """The program each language needs first, to tell whether a machine has it."""
    first = {key: re.sub(r"^\S+=\S+ ", "", item.build or item.run) for key, item in LANGUAGES.items()}
    return {key: text.split()[0] for key, text in first.items()}


def command(language, source, words=(), given=""):
    """What to run in a machine for one program. The folder is new each time and removed afterwards."""
    item = LANGUAGES.get(language)
    if item is None:
        raise LanguageError(f"unknown language {str(language)[:40]}; choose from {', '.join(LANGUAGES)}")
    for what, text in (("the program", source), ("the input", given)):
        if not isinstance(text, str) or len(text.encode()) > MAX_SOURCE:
            raise LanguageError(f"{what} is more than {MAX_SOURCE} bytes of text")
    if not isinstance(words, (list, tuple)) or not all(isinstance(w, str) and len(w) <= 200 for w in words):
        raise LanguageError("arguments are a list of short texts")
    if len(source.encode()) + len(given.encode()) > MAX_SOURCE:
        raise LanguageError(f"the program and its input are more than {MAX_SOURCE} bytes together")
    tool = tools()[language]
    file, sent, typed = item.file, *(base64.b64encode(t.encode()).decode() for t in (source, given))
    lines = [
        f"command -v {tool} >/dev/null || {{ echo '{item.title} is not installed here; install: {item.packages}' >&2; exit 127; }}",
        'folder=$(mktemp -d) && trap \'rm -rf "$folder"\' EXIT && cd "$folder" && export HOME=$folder',
        f"printf %s {sent} | base64 -d >{file}",
        f"printf %s {typed} | base64 -d >.given",
        *(
            [f"{{ {item.build}; }} >.build 2>&1 || {{ cat .build >&2; exit 125; }}; cat .build >&2"]
            if item.build
            else []
        ),
        f"{{ {item.run} {' '.join(map(shlex.quote, words))}; }} <.given",
    ]
    return ["/bin/sh", "-c", "\n".join(lines)]


if __name__ == "__main__":  # used by scripts/check-languages.sh, inside a container that has everything
    import subprocess
    import sys

    wrong = []
    for key, item in LANGUAGES.items():
        done = subprocess.run(command(key, item.sample), capture_output=True, text=True, timeout=300)
        said = (done.stdout + done.stderr).strip()
        good = done.returncode == 0 and (
            item.title.split()[0].lower() in said.lower() or (key == "wat" and "42" in said)
        )
        print(f"{'ok' if good else 'FAIL'}: {item.title}: {said[-300:]}", flush=True)
        wrong += [] if good else [key]
    print(
        f"{'FAIL ' + ' '.join(wrong) if wrong else 'PASS'}: {len(LANGUAGES) - len(wrong)} of {len(LANGUAGES)} languages"
    )
    sys.exit(bool(wrong))
