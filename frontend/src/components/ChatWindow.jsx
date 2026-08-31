import { useState, useRef, useEffect, useCallback } from 'react'
import {
  Send, MessageSquare, FileUp, Square, Copy, Check, Trash2, Wand2,
} from 'lucide-react'
import { askQuestionStream, errorMessage } from '../api/client'
import AgentTrace from './AgentTrace'
import AnswerText from './AnswerText'

const SUGGESTIONS = [
  'What is this document about?',
  'Summarize the key points',
  'What are the main sections?',
]

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard blocked (insecure context) — fail quietly
    }
  }

  return (
    <button className="copy-btn" onClick={copy} aria-label="Copy answer">
      {copied
        ? <Check size={12} strokeWidth={2} />
        : <Copy size={12} strokeWidth={1.75} />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

function ChatWindow({ onSourcesUpdate, hasDocuments, selectedDocIds }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const bottomRef = useRef(null)
  const abortRef = useRef(null)
  const textareaRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isLoading])

  // Grow the textarea with its content, up to a ceiling
  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }, [input])

  // Abort an in-flight stream if the component goes away
  useEffect(() => () => abortRef.current?.abort(), [])

  const handleStop = () => {
    abortRef.current?.abort()
    abortRef.current = null
  }

  const handleClear = () => {
    handleStop()
    setMessages([])
    setIsLoading(false)
    onSourcesUpdate([])
  }

  const handleSend = useCallback(async () => {
    const trimmed = input.trim()
    if (!trimmed || isLoading) return

    // History sent to the backend = the turns before this question
    const priorTurns = messages.map((m) => ({
      role: m.role,
      content: m.content,
    }))

    const userMsg = { role: 'user', content: trimmed }
    // Placeholder assistant turn that the stream fills in progressively
    const pending = {
      role: 'assistant',
      content: '',
      steps: [],
      trust: null,
      timings: null,
      sources: [],
      rewrittenTo: null,
      streaming: true,
    }

    setMessages([...messages, userMsg, pending])
    setInput('')
    setIsLoading(true)
    onSourcesUpdate([])

    const controller = new AbortController()
    abortRef.current = controller

    // Mutate only the final (assistant) message
    const patchLast = (patch) => {
      setMessages((prev) => {
        if (prev.length === 0) return prev
        const next = [...prev]
        const last = next[next.length - 1]
        if (last.role !== 'assistant') return prev
        next[next.length - 1] =
          typeof patch === 'function' ? patch(last) : { ...last, ...patch }
        return next
      })
    }

    try {
      await askQuestionStream(
        trimmed,
        priorTurns,
        selectedDocIds,
        (event) => {
          switch (event.type) {
            case 'question':
              if (event.rewritten) patchLast({ rewrittenTo: event.condensed })
              break
            case 'step':
              patchLast((last) => ({ ...last, steps: [...last.steps, event.step] }))
              break
            case 'sources':
              patchLast({ sources: event.sources })
              onSourcesUpdate(event.sources || [])
              break
            case 'token':
              patchLast((last) => ({ ...last, content: last.content + event.text }))
              break
            case 'answer':
              patchLast({ content: event.answer })
              break
            case 'trust':
              patchLast({ trust: event.trust })
              break
            case 'done':
              patchLast({ timings: event.timings, streaming: false })
              break
            case 'error':
              patchLast({
                content: event.message,
                isError: true,
                streaming: false,
              })
              break
            default:
              break
          }
        },
        controller.signal,
      )
      patchLast({ streaming: false })
    } catch (err) {
      if (err.name === 'AbortError') {
        patchLast((last) => ({
          ...last,
          streaming: false,
          content: last.content || 'Stopped.',
          stopped: true,
        }))
      } else {
        patchLast({
          content: errorMessage(err, 'Failed to get answer'),
          isError: true,
          streaming: false,
        })
        onSourcesUpdate([])
      }
    } finally {
      abortRef.current = null
      setIsLoading(false)
    }
  }, [input, isLoading, messages, selectedDocIds, onSourcesUpdate])

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const noDocsSelected = hasDocuments && selectedDocIds.length === 0

  return (
    <main className="chat-window">
      <div className="chat-header">
        <MessageSquare size={14} strokeWidth={1.75} />
        <h2>Chat</h2>
        {messages.length > 0 && (
          <button className="clear-btn" onClick={handleClear}>
            <Trash2 size={12} strokeWidth={1.75} />
            Clear
          </button>
        )}
      </div>

      <div className="messages">
        {messages.length === 0 && (
          <div className="welcome-msg">
            {hasDocuments ? (
              <>
                <div className="welcome-badge">
                  <MessageSquare size={22} strokeWidth={1.75} />
                </div>
                <h3>Ready when you are</h3>
                <p>Ask anything about your documents</p>
                <div className="suggestions">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      className="suggestion-chip"
                      onClick={() => setInput(s)}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </>
            ) : (
              <>
                <div className="welcome-badge">
                  <FileUp size={22} strokeWidth={1.75} />
                </div>
                <h3>Upload a document</h3>
                <p>Add a PDF, Word, PowerPoint or text file to begin</p>
              </>
            )}
          </div>
        )}

        {messages.map((msg, idx) => (
          <div key={idx} className={`message message-${msg.role}`}>
            <div className="message-role">
              {msg.role === 'user' ? 'You' : 'DocIntel'}
            </div>

            {msg.rewrittenTo && (
              <div className="rewrite-note">
                <Wand2 size={11} strokeWidth={1.9} />
                <span>Searched for: “{msg.rewrittenTo}”</span>
              </div>
            )}

            <div
              className={`message-content ${msg.isError ? 'message-error' : ''}`}
            >
              {msg.role === 'assistant' && !msg.isError ? (
                <AnswerText streaming={msg.streaming}>{msg.content}</AnswerText>
              ) : (
                msg.content
              )}
              {msg.streaming && !msg.content && (
                <span className="thinking">
                  <span></span><span></span><span></span>
                </span>
              )}
            </div>

            {msg.role === 'assistant' && (
              <>
                <AgentTrace
                  steps={msg.steps || []}
                  trust={msg.trust}
                  timings={msg.timings}
                  running={msg.streaming}
                />
                {!msg.streaming && msg.content && !msg.isError && (
                  <div className="message-actions">
                    <CopyButton text={msg.content} />
                  </div>
                )}
              </>
            )}
          </div>
        ))}

        <div ref={bottomRef} />
      </div>

      {noDocsSelected && (
        <div className="select-warning">
          No documents selected — pick at least one in the library to search.
        </div>
      )}

      <div className="input-area">
        <textarea
          ref={textareaRef}
          className="message-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            hasDocuments ? 'Ask a question…' : 'Upload a document to begin'
          }
          disabled={!hasDocuments || isLoading}
          rows={1}
        />

        {isLoading ? (
          <button
            className="send-btn send-btn-stop"
            onClick={handleStop}
            aria-label="Stop generating"
            title="Stop generating"
          >
            <Square size={13} strokeWidth={2.5} />
          </button>
        ) : (
          <button
            className="send-btn"
            onClick={handleSend}
            disabled={!hasDocuments || !input.trim()}
            aria-label="Send message"
          >
            <Send size={15} strokeWidth={1.75} />
          </button>
        )}
      </div>
    </main>
  )
}

export default ChatWindow
