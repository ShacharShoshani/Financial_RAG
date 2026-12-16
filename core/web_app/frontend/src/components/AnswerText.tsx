import type { ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { safeHref } from "./links";

/** The parts of a Markdown syntax tree node this file reads or builds. */
interface MdNode {
  type: string;
  value?: string;
  url?: string;
  children?: MdNode[];
}

const CITE_PREFIX = "#cite-";
// [3], and the grouped forms Gemini also writes: [3, 7] and [3][7].
const CITATION = /\[(\d+(?:\s*,\s*\d+)*)\]/g;

/** Split a text node around its [n] citations, turning each number into a link node. */
function splitCitations(text: string): MdNode[] {
  const nodes: MdNode[] = [];
  let last = 0;
  for (const match of text.matchAll(CITATION)) {
    if (match.index > last) nodes.push({ type: "text", value: text.slice(last, match.index) });
    for (const rank of (match[1] ?? "").split(",")) {
      const n = rank.trim();
      nodes.push({
        type: "link",
        url: `${CITE_PREFIX}${n}`,
        children: [{ type: "text", value: n }],
      });
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) nodes.push({ type: "text", value: text.slice(last) });
  return nodes;
}

/** Remark plugin: make [n] citations links, except inside code and existing links. */
function remarkCitations() {
  const walk = (node: MdNode): void => {
    if (!node.children || node.type === "link" || node.type === "inlineCode") return;
    node.children = node.children.flatMap((child) => {
      if (child.type === "text" && child.value) return splitCitations(child.value);
      walk(child);
      return [child];
    });
  };
  return (tree: MdNode) => walk(tree);
}

interface AnswerTextProps {
  text: string;
  /** How many sources the answer has: citations past this stay plain text. */
  sourceCount: number;
  onCite: (rank: number) => void;
}

/**
 * An assistant answer, rendered from the Markdown Gemini writes (bold, lists,
 * tables), with each [n] citation as a small link to source n. Raw HTML and
 * images in the answer are not rendered.
 */
export function AnswerText({ text, sourceCount, onCite }: AnswerTextProps) {
  const components: Components = {
    a({ href, children }) {
      if (href?.startsWith(CITE_PREFIX)) {
        const rank = Number(href.slice(CITE_PREFIX.length));
        if (!Number.isInteger(rank) || rank < 1 || rank > sourceCount) return <>[{children}]</>;
        return (
          <sup className="cite">
            <a
              href={href}
              aria-label={`Source ${rank}`}
              onClick={(event) => {
                event.preventDefault();
                onCite(rank);
              }}
            >
              {children}
            </a>
          </sup>
        );
      }
      const safe = safeHref(href ?? null);
      return safe ? (
        <a href={safe} target="_blank" rel="noopener noreferrer">
          {children}
        </a>
      ) : (
        <>{children}</>
      );
    },
    // Wide tables scroll inside the bubble instead of stretching it.
    table({ children }: { children?: ReactNode }) {
      return (
        <div className="answer__table">
          <table>{children}</table>
        </div>
      );
    },
  };

  return (
    <div className="answer">
      <Markdown
        remarkPlugins={[remarkGfm, remarkCitations]}
        components={components}
        disallowedElements={["img"]}
        unwrapDisallowed
      >
        {text}
      </Markdown>
    </div>
  );
}
