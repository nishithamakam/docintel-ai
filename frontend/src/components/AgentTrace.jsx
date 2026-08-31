import { useState } from 'react'
import {
  Search, List, PenLine, ShieldCheck, RefreshCw, Workflow,
  ChevronRight, CheckCircle2, AlertTriangle, Loader2,
} from 'lucide-react'

/** Backend sends a short icon name per agent; map it to a lucide component. */
const ICONS = {
  search: Search,
  list: List,
  pen: PenLine,
  shield: ShieldCheck,
  refresh: RefreshCw,
}

function trustTone(trust) {
  if (!trust) return 'unknown'
  if (trust.score >= 0.85) return 'high'
  if (trust.score >= 0.6) return 'medium'
  return 'low'
}

const TONE_LABEL = {
  high: 'Verified',
  medium: 'Partly verified',
  low: 'Unverified',
  unknown: 'Not checked',
}

/**
 * Renders the multi-agent pipeline trace for one answer: what each agent
 * did, how long it took, and the Critic's faithfulness report.
 *
 * `running` keeps the panel informative while the stream is still open.
 */
function AgentTrace({ steps = [], trust, timings, running = false }) {
  const [open, setOpen] = useState(false)
  const [openStep, setOpenStep] = useState(null)

  if (steps.length === 0 && !running) return null

  const tone = trustTone(trust)
  const totalTime = timings
    ? Object.values(timings).reduce((a, b) => a + b, 0)
    : steps.reduce((a, s) => a + (s.duration_s || 0), 0)

  return (
    <div className="agent-trace">
      <button
        className="trace-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <ChevronRight
          size={13}
          strokeWidth={2}
          className={`trace-chevron ${open ? 'trace-chevron-open' : ''}`}
        />
        <Workflow size={13} strokeWidth={1.75} className="trace-icon" />
        <span className="trace-title">
          {running ? 'Agents working' : `${steps.length} agent${steps.length !== 1 ? 's' : ''}`}
        </span>

        {totalTime > 0 && (
          <span className="trace-time">{totalTime.toFixed(1)}s</span>
        )}

        {trust && (
          <span className={`trust-pill trust-${tone}`}>
            {tone === 'high'
              ? <CheckCircle2 size={11} strokeWidth={2} />
              : <AlertTriangle size={11} strokeWidth={2} />}
            {TONE_LABEL[tone]} · {Math.round(trust.score * 100)}%
          </span>
        )}
      </button>

      {open && (
        <div className="trace-body">
          <ol className="trace-steps">
            {steps.map((step, idx) => {
              const Icon = ICONS[step.icon] || Workflow
              const isOpen = openStep === idx
              return (
                <li key={idx} className="trace-step">
                  <div className="trace-step-head">
                    <span className="trace-step-icon">
                      <Icon size={12} strokeWidth={1.9} />
                    </span>
                    <span className="trace-step-agent">{step.agent}</span>
                    <span className="trace-step-summary">{step.summary}</span>
                    <span className="trace-step-time">
                      {(step.duration_s ?? 0).toFixed(1)}s
                    </span>
                    {step.details && (
                      <button
                        className="trace-step-more"
                        onClick={() => setOpenStep(isOpen ? null : idx)}
                        aria-expanded={isOpen}
                      >
                        {isOpen ? 'Hide' : 'Details'}
                      </button>
                    )}
                  </div>

                  {isOpen && step.details && (
                    <pre className="trace-step-details">{step.details}</pre>
                  )}
                </li>
              )
            })}

            {running && (
              <li className="trace-step trace-step-pending">
                <div className="trace-step-head">
                  <span className="trace-step-icon">
                    <Loader2 size={12} strokeWidth={1.9} className="spin" />
                  </span>
                  <span className="trace-step-summary">Working…</span>
                </div>
              </li>
            )}
          </ol>

          {trust && (
            <div className={`trust-report trust-report-${tone}`}>
              <div className="trust-report-head">
                <ShieldCheck size={12} strokeWidth={1.9} />
                <span>Faithfulness check</span>
                <span className="trust-report-score">
                  {Math.round(trust.score * 100)}%
                </span>
              </div>
              <p className="trust-verdict">{trust.verdict}</p>
              {trust.issues?.length > 0 && (
                <ul className="trust-issues">
                  {trust.issues.map((issue, i) => (
                    <li key={i}>{issue}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default AgentTrace
