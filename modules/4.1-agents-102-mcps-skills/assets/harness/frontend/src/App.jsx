import { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { fetchBudget, resetConversation, sendMessage, subscribeEvents } from './api';

const MAX_LOG = 500;

function fmt(n) {
    return new Intl.NumberFormat().format(n ?? 0);
}

function pct(value, limit) {
    if (!limit) return 0;
    return Math.min(100, Math.round((value / limit) * 100));
}

function clock(ts) {
    if (!ts) return '';
    return new Date(ts * 1000).toLocaleTimeString();
}

function prettyArgs(args) {
    if (args === null || args === undefined) return '';
    if (typeof args === 'string') return args;
    try {
        return JSON.stringify(args, null, 2);
    } catch {
        return String(args);
    }
}

// ---- the live "behind the scenes" log -------------------------------------

function LogLine({ event }) {
    const { kind } = event;

    if (kind === 'server_ready') {
        return (
            <div className={`log-line log-server log-server-${event.category ?? ''}`}>
                <span className="log-icon">▸</span>
                <span className="log-text">
                    server ready · <b>{event.name}</b> <em>{event.category}</em>
                </span>
            </div>
        );
    }
    if (kind === 'server_failed') {
        return (
            <div className="log-line log-failed">
                <span className="log-icon">⚠</span>
                <span className="log-text">
                    server failed · <b>{event.name}</b> — {event.error}
                </span>
            </div>
        );
    }
    if (kind === 'turn_start') {
        return (
            <div className="log-line log-turn">
                <span className="log-icon">›</span>
                <span className="log-text">
                    you asked: <i>{event.message}</i>
                </span>
            </div>
        );
    }
    if (kind === 'tool_call') {
        const isCode = event.tool_name === 'run_code';
        const isSearch = Boolean(event.meta);
        return (
            <div
                className={`log-line log-call ${isCode ? 'log-code' : ''} ${
                    isSearch ? 'log-search' : ''
                }`}
            >
                <span className="log-icon">→</span>
                <span className="log-text">
                    <b>{event.tool_name}</b>
                    {isCode && <span className="log-badge log-badge-code">code mode</span>}
                    {isSearch && (
                        <span className="log-badge log-badge-search">tool discovery</span>
                    )}
                    {event.args !== undefined && event.args !== '' && (
                        <pre className="log-args">{prettyArgs(event.args)}</pre>
                    )}
                </span>
            </div>
        );
    }
    if (kind === 'tool_result') {
        return (
            <div className="log-line log-result">
                <span className="log-icon">←</span>
                <span className="log-text">
                    <b>{event.tool_name}</b> returned{' '}
                    <span className="log-size">{fmt(event.size_chars)} chars</span>
                </span>
            </div>
        );
    }
    if (kind === 'overflowed') {
        return (
            <div className="log-line log-overflow">
                <span className="log-icon">✗</span>
                <span className="log-text">
                    context window overflowed — {fmt(event.used)} / {fmt(event.limit)} tokens
                </span>
            </div>
        );
    }
    if (kind === 'turn_end') {
        return (
            <div className="log-line log-end">
                <span className="log-icon">✓</span>
                <span className="log-text">turn complete</span>
            </div>
        );
    }
    if (kind === 'error') {
        return (
            <div className="log-line log-failed">
                <span className="log-icon">⚠</span>
                <span className="log-text">{event.message}</span>
            </div>
        );
    }
    // 'budget' and any other bookkeeping events are not rendered as lines.
    return null;
}

function LogPanel({ events, open, onToggle }) {
    const scrollRef = useRef(null);

    useEffect(() => {
        const node = scrollRef.current;
        if (node) node.scrollTop = node.scrollHeight;
    }, [events]);

    const visible = events.filter((e) => e.kind !== 'budget');

    return (
        <aside className={`log-col ${open ? '' : 'log-col-closed'}`}>
            <header className="log-head">
                <span className="log-title">Behind the scenes</span>
                <button type="button" className="log-toggle" onClick={onToggle}>
                    {open ? 'Hide' : 'Show'}
                </button>
            </header>
            {open && (
                <div className="log-body" ref={scrollRef}>
                    {visible.length === 0 ? (
                        <p className="log-empty">
                            Waiting for the servers and the first question…
                        </p>
                    ) : (
                        visible.map((event) => (
                            <div className="log-row" key={event.seq}>
                                <span className="log-ts">{clock(event.ts)}</span>
                                <LogLine event={event} />
                            </div>
                        ))
                    )}
                </div>
            )}
        </aside>
    );
}

// ---- the model-sourced budget bar -----------------------------------------

function BudgetPanel({ budget }) {
    if (!budget) {
        return (
            <footer className="budget">
                <p className="budget-loading">Measuring the context budget…</p>
            </footer>
        );
    }
    const used = budget.used ?? 0;
    const limit = budget.limit ?? 0;
    const fill = pct(used, limit);

    return (
        <footer className={`budget ${budget.overflowed ? 'budget-over' : ''}`}>
            <div className="budget-title">
                <span className="budget-label">Context window</span>
                <span className="budget-total">
                    {fmt(used)} / {fmt(limit)} tk
                </span>
            </div>

            <div className="budget-meter" aria-hidden="true">
                <div className="budget-fill" style={{ width: `${fill}%` }} />
            </div>

            <div className="budget-stats">
                <span>
                    used <b>{fill}%</b>
                </span>
                {budget.overflowed && <span className="budget-flag">overflowed</span>}
            </div>

            <div className="budget-flags">
                {budget.tool_search && <span className="pill pill-on">tool search</span>}
                {budget.code_mode && <span className="pill pill-on">code mode</span>}
            </div>
        </footer>
    );
}

// ---- the app --------------------------------------------------------------

export default function App() {
    const [budget, setBudget] = useState(null);
    const [messages, setMessages] = useState([]);
    const [draft, setDraft] = useState('');
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState('');
    const [logEvents, setLogEvents] = useState([]);
    const [logOpen, setLogOpen] = useState(true);
    const convoRef = useRef(null);

    useEffect(() => {
        fetchBudget()
            .then(setBudget)
            .catch((err) => setNote(err.message));
    }, []);

    useEffect(() => {
        const unsubscribe = subscribeEvents((event) => {
            setLogEvents((prev) => [...prev, event].slice(-MAX_LOG));
            if (event.kind === 'budget' || event.kind === 'overflowed') {
                setBudget((prev) => ({ ...prev, ...event }));
            }
        });
        return unsubscribe;
    }, []);

    useEffect(() => {
        const node = convoRef.current;
        if (node) node.scrollTop = node.scrollHeight;
    }, [messages]);

    async function onSend(event) {
        event.preventDefault();
        const text = draft.trim();
        if (!text || busy) return;
        setMessages((prev) => [...prev, { role: 'user', text }]);
        setDraft('');
        setBusy(true);
        setNote('');
        try {
            const reply = await sendMessage(text);
            setMessages((prev) => [...prev, { role: 'bot', text: reply.reply }]);
            if (reply.budget) setBudget((prev) => ({ ...prev, ...reply.budget }));
        } catch (err) {
            setNote(err.message);
        } finally {
            setBusy(false);
        }
    }

    async function onReset() {
        if (busy) return;
        try {
            await resetConversation();
            setMessages([]);
            setLogEvents((prev) => prev.filter((e) => e.kind.startsWith('server_')));
            setNote('');
            const fresh = await fetchBudget();
            setBudget(fresh);
        } catch (err) {
            setNote(err.message);
        }
    }

    return (
        <div className="app-shell">
            <div className={`harness-card ${logOpen ? '' : 'harness-card-solo'}`}>
                <header className="hero-copy">
                    <div className="hero-row">
                        <div>
                            <p className="eyebrow">Agents 102 · the flooded room</p>
                            <h1>One model, a dozen servers</h1>
                            <p className="subcopy">
                                A small assistant wired to a pile of MCP servers.
                            </p>
                        </div>
                        <button type="button" className="reset-btn" onClick={onReset} disabled={busy}>
                            Reset
                        </button>
                    </div>
                </header>

                <div className="workspace">
                    <section className="conversation-col">
                        <div className="message-panel" ref={convoRef}>
                            {messages.length === 0 && (
                                <div className="bubble bubble-bot">
                                    <span className="bubble-role">harness</span>
                                    <p>
                                        Ask me to find a beer, or to summarize the whole
                                        inventory by style — then watch the budget bar below.
                                    </p>
                                </div>
                            )}
                            {messages.map((m, i) => (
                                <div key={i} className={`bubble bubble-${m.role}`}>
                                    <span className="bubble-role">
                                        {m.role === 'bot' ? 'agent' : 'you'}
                                    </span>
                                    {m.role === 'bot' ? (
                                        <div className="bubble-md">
                                            <ReactMarkdown remarkPlugins={[remarkGfm]}>
                                                {m.text}
                                            </ReactMarkdown>
                                        </div>
                                    ) : (
                                        <p>{m.text}</p>
                                    )}
                                </div>
                            ))}
                            {note && <p className="harness-note">{note}</p>}
                        </div>

                        <form className="composer" onSubmit={onSend}>
                            <input
                                value={draft}
                                onChange={(e) => setDraft(e.target.value)}
                                placeholder="e.g. find a hoppy IPA, or summarize the inventory by style"
                                disabled={busy}
                            />
                            <button type="submit" disabled={busy || !draft.trim()}>
                                {busy ? 'Thinking…' : 'Send'}
                            </button>
                        </form>
                    </section>

                    <LogPanel
                        events={logEvents}
                        open={logOpen}
                        onToggle={() => setLogOpen((v) => !v)}
                    />
                </div>

                <BudgetPanel budget={budget} />
            </div>
        </div>
    );
}
