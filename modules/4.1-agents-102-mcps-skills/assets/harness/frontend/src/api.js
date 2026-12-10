const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000';

async function parseError(response) {
    let detail = 'The harness backend could not respond.';
    try {
        const payload = await response.json();
        if (typeof payload.detail === 'string') {
            detail = payload.detail;
        }
    } catch {
        // Ignore JSON parse failures; keep the generic message.
    }
    return new Error(detail);
}

export async function fetchBudget() {
    const response = await fetch(`${API_BASE_URL}/api/budget`);
    if (!response.ok) {
        throw await parseError(response);
    }
    return response.json();
}

export async function sendMessage(message) {
    const response = await fetch(`${API_BASE_URL}/api/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message }),
    });
    if (!response.ok) {
        throw await parseError(response);
    }
    return response.json();
}

export async function resetConversation() {
    const response = await fetch(`${API_BASE_URL}/api/reset`, { method: 'POST' });
    if (!response.ok) {
        throw await parseError(response);
    }
    return response.json();
}

// Subscribe to the live "behind the scenes" event stream. Returns an unsubscribe
// function; `onEvent` is called with each parsed event ({ seq, ts, kind, ... }).
export function subscribeEvents(onEvent) {
    const source = new EventSource(`${API_BASE_URL}/api/events`);
    source.onmessage = (message) => {
        try {
            onEvent(JSON.parse(message.data));
        } catch {
            // Ignore malformed frames (e.g. comments / keep-alive pings).
        }
    };
    return () => source.close();
}
