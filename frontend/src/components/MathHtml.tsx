import { useMemo } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";

interface MathHtmlProps {
  content: string | null | undefined;
  className?: string;
}

function renderLatex(expr: string, displayMode = false): string {
  const cleaned = expr.replace(/\\\\/g, "\\").trim();
  if (!cleaned) return "";
  try {
    return katex.renderToString(cleaned, {
      displayMode,
      throwOnError: false,
      strict: false,
    });
  } catch {
    return cleaned;
  }
}

/**
 * Safely renders HTML + <span class="latex">\\(...\\)</span> / \\(...\\) / $...$ with KaTeX.
 * Strips dangerous tags/attributes and gracefully falls back to plain text on malformed LaTeX.
 */
function transformHtmlWithKatex(raw: string): string {
  // Strip script/style/iframe and inline event handlers
  let html = raw
    .replace(/<(script|style|iframe)\b[^>]*>[\s\S]*?<\/\1>/gi, "")
    .replace(/\son\w+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "");

  // 1. <span class="latex">\\(...\\)</span> or \(...\)
  html = html.replace(
    /<span[^>]*class=["'][^"']*latex[^"']*["'][^>]*>([\s\S]*?)<\/span>/gi,
    (_m, inner: string) => {
      const stripped = inner
        .replace(/^\\{1,2}\(/, "")
        .replace(/\\{1,2}\)$/, "")
        .replace(/^\\{1,2}\[/, "")
        .replace(/\\{1,2}\]$/, "")
        .replace(/^\$\$?/, "")
        .replace(/\$\$?$/, "")
        .replace(/&lt;/g, "<")
        .replace(/&gt;/g, ">")
        .replace(/&amp;/g, "&");
      return renderLatex(stripped, false);
    }
  );

  // 2. Standalone \( ... \) or \\( ... \\)
  html = html.replace(/\\{1,2}\(([\s\S]*?)\\{1,2}\)/g, (_m, expr: string) =>
    renderLatex(expr, false)
  );

  // 3. Display $$ ... $$
  html = html.replace(/\$\$([\s\S]*?)\$\$/g, (_m, expr: string) => renderLatex(expr, true));

  // 4. Inline $ ... $
  html = html.replace(/\$([^$\n]+?)\$/g, (_m, expr: string) => renderLatex(expr, false));

  return html;
}

export function MathHtml({ content, className }: MathHtmlProps) {
  const rendered = useMemo(() => {
    if (!content) return "";
    return transformHtmlWithKatex(content);
  }, [content]);

  if (!content) {
    return <span className="muted">（无内容）</span>;
  }

  return (
    <div
      className={`math-content ${className ?? ""}`}
      dangerouslySetInnerHTML={{ __html: rendered }}
    />
  );
}
