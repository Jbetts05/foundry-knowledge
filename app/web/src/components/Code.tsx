import { Fragment, useMemo, type ReactNode } from "react";

// A deliberately tiny highlighter: one combined regex per language, enough to make
// GQL, Python and JSON readable without pulling in a highlighting library.

type Lang = "gql" | "python" | "json" | "text";

const GQL_KEYWORDS =
  "MATCH|OPTIONAL|WHERE|RETURN|ORDER|BY|LIMIT|SKIP|OFFSET|AS|AND|OR|NOT|XOR|IN|IS|NULL|DISTINCT|ASC|DESC|ASCENDING|DESCENDING|COUNT|SUM|AVG|MIN|MAX|COLLECT|COLLECT_LIST|LET|FILTER|FOR|WITH|UNION|ALL|CASE|WHEN|THEN|ELSE|END|EXISTS|TRUE|FALSE|LOWER|UPPER|CONTAINS|STARTS|ENDS|GROUP|NEXT|YIELD|CALL|USE|ANY|SHORTEST|WALK|TRAIL|ACYCLIC|SIMPLE";

const PY_KEYWORDS =
  "False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield|match|case";

const RULES: Record<Exclude<Lang, "text">, [string, string][]> = {
  gql: [
    ["comment", String.raw`//[^\n]*|/\*[\s\S]*?\*/`],
    ["string", String.raw`'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"`],
    ["label", String.raw`\x60[^\x60\n]*\x60`],
    ["label", String.raw`(?<=[:|&!])\s*[A-Za-z_][A-Za-z0-9_]*`],
    ["keyword", String.raw`\b(?:${GQL_KEYWORDS})\b`],
    ["number", String.raw`\b\d+(?:\.\d+)?\b`],
    ["punct", String.raw`-\[|\]->|<-\[|\]-|->|<-`],
  ],
  python: [
    ["string", String.raw`[rbfu]{0,2}(?:"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')`],
    ["comment", String.raw`#[^\n]*`],
    ["decorator", String.raw`^\s*@[\w.]+`],
    ["keyword", String.raw`\b(?:${PY_KEYWORDS})\b`],
    ["func", String.raw`(?<=\bdef\s+|\bclass\s+)[A-Za-z_]\w*`],
    ["number", String.raw`\b\d+(?:\.\d+)?\b`],
  ],
  json: [
    ["key", String.raw`"(?:[^"\\]|\\.)*"(?=\s*:)`],
    ["string", String.raw`"(?:[^"\\]|\\.)*"`],
    ["number", String.raw`-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b`],
    ["keyword", String.raw`\b(?:true|false|null)\b`],
  ],
};

const COMPILED = Object.fromEntries(
  Object.entries(RULES).map(([lang, rules]) => [
    lang,
    {
      names: rules.map(([name]) => name),
      re: new RegExp(rules.map(([, src]) => `(${src})`).join("|"), lang === "gql" ? "gim" : "gm"),
    },
  ]),
) as Record<Exclude<Lang, "text">, { names: string[]; re: RegExp }>;

export function highlight(source: string, lang: Lang): ReactNode[] {
  if (lang === "text") return [source];
  const { names, re } = COMPILED[lang];
  const out: ReactNode[] = [];
  let last = 0;
  re.lastIndex = 0;
  for (const m of source.matchAll(re)) {
    const at = m.index ?? 0;
    if (at > last) out.push(source.slice(last, at));
    const group = m.slice(1).findIndex((g) => g !== undefined);
    out.push(
      <span key={at} className={`tok-${names[group] ?? "plain"}`}>
        {m[0]}
      </span>,
    );
    last = at + m[0].length;
  }
  if (last < source.length) out.push(source.slice(last));
  return out;
}

export function CodeBlock({
  code,
  lang = "text",
  lineNumbers = false,
  maxHeight,
  className = "",
}: {
  code: string;
  lang?: Lang;
  lineNumbers?: boolean;
  maxHeight?: number | string;
  className?: string;
}) {
  const tokens = useMemo(() => highlight(code, lang), [code, lang]);
  const lines = lineNumbers ? code.split("\n").length : 0;
  return (
    <div className={`code-block ${className}`} style={maxHeight ? { maxHeight } : undefined}>
      {lineNumbers && (
        <div className="code-gutter" aria-hidden>
          {Array.from({ length: lines }, (_, i) => (
            <Fragment key={i}>
              {i + 1}
              {"\n"}
            </Fragment>
          ))}
        </div>
      )}
      <pre className={`code lang-${lang}`}>
        <code>{tokens}</code>
      </pre>
    </div>
  );
}
