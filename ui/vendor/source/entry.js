export { Terminal } from '@xterm/xterm';
export { FitAddon } from '@xterm/addon-fit';
export { basicSetup } from 'codemirror';
export { EditorView, keymap } from '@codemirror/view';
export { EditorState, Compartment } from '@codemirror/state';
export { indentWithTab } from '@codemirror/commands';
import { StreamLanguage, HighlightStyle, syntaxHighlighting } from '@codemirror/language';
import { tags } from '@lezer/highlight';
import { c, cpp, java, csharp, objectiveC, scala, kotlin } from '@codemirror/legacy-modes/mode/clike';
import { rust } from '@codemirror/legacy-modes/mode/rust';
import { go } from '@codemirror/legacy-modes/mode/go';
import { d } from '@codemirror/legacy-modes/mode/d';
import { swift } from '@codemirror/legacy-modes/mode/swift';
import { crystal } from '@codemirror/legacy-modes/mode/crystal';
import { gas } from '@codemirror/legacy-modes/mode/gas';
import { wast } from '@codemirror/legacy-modes/mode/wast';
import { forth } from '@codemirror/legacy-modes/mode/forth';
import { commonLisp } from '@codemirror/legacy-modes/mode/commonlisp';
import { scheme } from '@codemirror/legacy-modes/mode/scheme';
import { clojure } from '@codemirror/legacy-modes/mode/clojure';
import { haskell } from '@codemirror/legacy-modes/mode/haskell';
import { oCaml, sml } from '@codemirror/legacy-modes/mode/mllike';
import { erlang } from '@codemirror/legacy-modes/mode/erlang';
import { python } from '@codemirror/legacy-modes/mode/python';
import { javascript, typescript } from '@codemirror/legacy-modes/mode/javascript';
import { ruby } from '@codemirror/legacy-modes/mode/ruby';
import { perl } from '@codemirror/legacy-modes/mode/perl';
import { lua } from '@codemirror/legacy-modes/mode/lua';
import { tcl } from '@codemirror/legacy-modes/mode/tcl';
import { shell } from '@codemirror/legacy-modes/mode/shell';
import { sqlite } from '@codemirror/legacy-modes/mode/sql';
import { r } from '@codemirror/legacy-modes/mode/r';
import { octave } from '@codemirror/legacy-modes/mode/octave';
import { fortran } from '@codemirror/legacy-modes/mode/fortran';
import { pascal } from '@codemirror/legacy-modes/mode/pascal';
import { cobol } from '@codemirror/legacy-modes/mode/cobol';
import { vb } from '@codemirror/legacy-modes/mode/vb';
import { toml } from '@codemirror/legacy-modes/mode/toml';

const modes = {
  c, cpp, java, csharp, objc: objectiveC, vala: csharp, rust, go, d, swift, crystal, asm: gas, wat: wast, forth,
  commonlisp: commonLisp, elisp: commonLisp, scheme, racket: scheme, clojure, haskell, ocaml: oCaml, erlang,
  elixir: ruby, python, javascript, typescript, php: c, ruby, perl, lua, tcl, bash: shell, awk: c, sql: sqlite, r,
  octave, fortran, pascal, algol68: pascal, ada: pascal, cobol, basic: vb, toml,
};
export const language = name => (modes[name] ? StreamLanguage.define(modes[name]) : []);
// Colours come from the page, so that they follow its light and dark look.
export const colours = syntaxHighlighting(HighlightStyle.define([
  { tag: [tags.keyword, tags.operatorKeyword, tags.modifier], color: 'var(--code-word)' },
  { tag: [tags.string, tags.special(tags.string), tags.character], color: 'var(--code-text)' },
  { tag: [tags.number, tags.bool, tags.atom], color: 'var(--code-number)' },
  { tag: [tags.comment, tags.meta], color: 'var(--soft)', fontStyle: 'italic' },
  { tag: [tags.definition(tags.variableName), tags.function(tags.variableName), tags.typeName], color: 'var(--code-name)' },
]));
