const API_BASE_URL = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000';

export async function requestChatReply(payload) {
    const response = await fetch(`${API_BASE_URL}/api/chat`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
    });

    if (!response.ok) {
        let detail = 'The backend could not answer right now.';

        try {
            const errorPayload = await response.json();

            if (typeof errorPayload.detail === 'string') {
                detail = errorPayload.detail;
            }
        } catch {
            // Ignore JSON parsing failures and fall back to the generic message.
        }

        throw new Error(detail);
    }

    return response.json();
}

export async function requestPickupOrder(payload) {
    const response = await fetch(`${API_BASE_URL}/api/orders`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
    });

    if (!response.ok) {
        let detail = 'The order could not be booked right now.';

        try {
            const errorPayload = await response.json();

            if (typeof errorPayload.detail === 'string') {
                detail = errorPayload.detail;
            }
        } catch {
            // Ignore JSON parsing failures and fall back to the generic message.
        }

        throw new Error(detail);
    }

    return response.json();
}
