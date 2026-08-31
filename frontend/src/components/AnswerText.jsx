import Markdown from 'react-markdown'

/**
 * Renders an assistant answer.
 *
 * The Reporter agent is prompted to use markdown (bold, bullets, headings),
 * so rendering it is what turns `**bold**` into actual bold instead of
 * showing the asterisks to the user.
 *
 * While the answer is still streaming we deliberately show plain text:
 * half-received markdown (`**bold` with no closing pair, a list item mid
 * line) reflows on every token, and a block-level <p> would push the
 * typing caret onto its own line. Once the stream closes we render the
 * finished markdown.
 *
 * Safety: react-markdown does not render raw HTML unless the `rehype-raw`
 * plugin is added, so model output cannot inject markup. Keep it that way.
 *
 * Styling lives under `.answer-markdown` in index.css.
 */

const COMPONENTS = {
  // Links in model output open safely and cannot reach window.opener.
  // Props are listed explicitly rather than spread: react-markdown also
  // passes its AST `node`, which would land on the DOM as a stray attribute.
  a: ({ href, title, children }) => (
    <a href={href} title={title} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
}

function AnswerText({ children, streaming = false }) {
  const text = typeof children === 'string' ? children : ''

  if (streaming) {
    return (
      <div className="answer-text">
        {text}
        {text && <span className="caret" />}
      </div>
    )
  }

  return (
    <div className="answer-text answer-markdown">
      <Markdown components={COMPONENTS}>{text}</Markdown>
    </div>
  )
}

export default AnswerText
