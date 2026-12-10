import { useEffect, useRef, useState } from 'react';

import { requestChatReply } from './api';

const emptyCart = {
    items: [],
    total_items: 0,
};

const initialMessages = [
    {
        id: 1,
        role: 'bot',
        content: 'Candy Counter is ready. Tell me what you want, and I can search, build your cart, and prepare a pickup booking.',
        products: [],
    },
];

let nextMessageId = 2;

function getTodayDateInputValue() {
    const today = new Date();
    const year = today.getFullYear();
    const month = String(today.getMonth() + 1).padStart(2, '0');
    const day = String(today.getDate()).padStart(2, '0');

    return `${year}-${month}-${day}`;
}

function createMessage(role, content, options = {}) {
    return {
        id: nextMessageId++,
        role,
        content,
        products: options.products ?? [],
    };
}

function renderInlineText(text) {
    const segments = text.split(/(\*\*[^*]+\*\*)/g);

    return segments.map((segment, index) => {
        if (segment.startsWith('**') && segment.endsWith('**')) {
            return <strong key={`${segment}-${index}`}>{segment.slice(2, -2)}</strong>;
        }

        return segment;
    });
}

function ProductCard({ product, onAddToOrder, disabled }) {
    const canPickup = product.pickup_available !== false;
    const allergens = product.allergens?.length ? product.allergens.join(', ') : null;
    const availability = product.availability_summary ?? 'Schedule varies';

    return (
        <article className="product-card">
            <div className="product-card-header">
                <div>
                    <h3>{product.name}</h3>
                    {product.brand ? <p>{product.brand}</p> : null}
                </div>
                {product.price ? <span className="product-price">{product.price}</span> : null}
            </div>

            <dl className="product-facts">
                {product.stock_quantity !== null && product.stock_quantity !== undefined ? (
                    <div>
                        <dt>Stock</dt>
                        <dd>{product.stock_quantity}</dd>
                    </div>
                ) : null}
                {product.aisle ? (
                    <div>
                        <dt>Aisle</dt>
                        <dd>{product.aisle}</dd>
                    </div>
                ) : null}
                <div>
                    <dt>Pickup</dt>
                    <dd>{canPickup ? 'Yes' : 'No'}</dd>
                </div>
            </dl>

            <p className="product-availability">{availability}</p>

            {allergens ? <p className="product-allergens">Allergens: {allergens}</p> : null}

            <button
                className="product-add-button"
                type="button"
                onClick={() => onAddToOrder(product)}
                disabled={!canPickup || disabled}
            >
                {canPickup ? 'Add to pickup order' : 'Pickup unavailable'}
            </button>
        </article>
    );
}

function ProductCards({ products, onAddToOrder, disabled }) {
    return (
        <div className="product-grid">
            {products.map((product) => (
                <ProductCard
                    key={product.product_id}
                    product={product}
                    onAddToOrder={onAddToOrder}
                    disabled={disabled}
                />
            ))}
        </div>
    );
}

function renderBotContent(content, products, onAddToOrder, onShowMore, canShowMore, disabled) {
    return (
        <div className="bot-response">
            {content ? <p>{renderInlineText(content)}</p> : null}
            {products.length > 0 ? (
                <ProductCards
                    products={products}
                    onAddToOrder={onAddToOrder}
                    disabled={disabled}
                />
            ) : null}
            {canShowMore ? (
                <button
                    className="more-options-button"
                    type="button"
                    onClick={onShowMore}
                    disabled={disabled}
                >
                    Show more options
                </button>
            ) : null}
        </div>
    );
}

function MessageContent({ message, onAddToOrder, onShowMore, canShowMore, disabled }) {
    if (message.role === 'bot') {
        return renderBotContent(
            message.content,
            message.products,
            onAddToOrder,
            onShowMore,
            canShowMore,
            disabled,
        );
    }

    return <p>{message.content}</p>;
}

function OrderPanel({
    cart,
    pickupDate,
    pendingBooking,
    orderConfirmation,
    isBusy,
    onPickupDateChange,
    onQuantityChange,
    onRemoveItem,
    onPrepareBooking,
    onConfirmBooking,
}) {
    const itemCount = cart.total_items;

    return (
        <aside className="order-panel" aria-label="Pickup order">
            <div className="order-panel-header">
                <p className="eyebrow">Pickup Order</p>
                <h2>{itemCount ? `${itemCount} item${itemCount === 1 ? '' : 's'}` : 'No items'}</h2>
            </div>

            <div className="order-items">
                {cart.items.length === 0 ? (
                    <p className="order-empty">Add pickup-ready products from the chat.</p>
                ) : (
                    cart.items.map((item) => (
                        <article className="order-item" key={item.product_id}>
                            <div>
                                <h3>{item.name}</h3>
                                {item.price ? <p>{item.price}</p> : null}
                                {item.availability_summary ? (
                                    <p>{item.availability_summary}</p>
                                ) : null}
                            </div>
                            <div className="quantity-control" aria-label={`${item.name} quantity`}>
                                <button
                                    type="button"
                                    onClick={() => onQuantityChange(item, item.quantity - 1)}
                                    disabled={isBusy}
                                >
                                    -
                                </button>
                                <span>{item.quantity}</span>
                                <button
                                    type="button"
                                    onClick={() => onQuantityChange(item, item.quantity + 1)}
                                    disabled={isBusy}
                                >
                                    +
                                </button>
                            </div>
                            <button
                                className="remove-item-button"
                                type="button"
                                onClick={() => onRemoveItem(item)}
                                disabled={isBusy}
                            >
                                Remove
                            </button>
                        </article>
                    ))
                )}
            </div>

            <form className="pickup-form" onSubmit={onPrepareBooking}>
                <label htmlFor="pickup-date">Pickup date</label>
                <input
                    id="pickup-date"
                    type="date"
                    min={getTodayDateInputValue()}
                    value={pickupDate}
                    onChange={(event) => onPickupDateChange(event.target.value)}
                    disabled={isBusy}
                />
                <button type="submit" disabled={cart.items.length === 0 || !pickupDate || isBusy}>
                    Prepare pickup
                </button>
            </form>

            {pendingBooking ? (
                <div className="order-status order-status-pending">
                    <p>Pickup ready to confirm for {pendingBooking.pickup_date}.</p>
                    <button type="button" onClick={onConfirmBooking} disabled={isBusy}>
                        Confirm booking
                    </button>
                </div>
            ) : null}
            {orderConfirmation ? (
                <p className="order-status">
                    Order {orderConfirmation.order_id} confirmed for {orderConfirmation.pickup_date}.
                </p>
            ) : null}
        </aside>
    );
}

function App() {
    const [draft, setDraft] = useState('');
    const [messages, setMessages] = useState(initialMessages);
    const [isSending, setIsSending] = useState(false);
    const [sessionId, setSessionId] = useState(null);
    const [cart, setCart] = useState(emptyCart);
    const [pendingBooking, setPendingBooking] = useState(null);
    const [orderConfirmation, setOrderConfirmation] = useState(null);
    const [pickupDate, setPickupDate] = useState(getTodayDateInputValue());
    const messageEndRef = useRef(null);

    useEffect(() => {
        messageEndRef.current?.scrollIntoView({ block: 'end' });
    }, [messages, isSending]);

    async function sendAgentRequest({ message, action, userText }) {
        const trimmedMessage = message.trim();
        const displayText = userText ?? trimmedMessage;

        if ((!trimmedMessage && !action) || isSending) {
            return;
        }

        setIsSending(true);

        if (displayText) {
            setMessages((currentMessages) => [
                ...currentMessages,
                createMessage('user', displayText),
            ]);
        }

        try {
            const response = await requestChatReply({
                message: trimmedMessage,
                session_id: sessionId,
                action,
            });

            setSessionId(response.session_id);
            setCart(response.cart ?? emptyCart);
            setPendingBooking(response.pending_booking ?? null);
            setOrderConfirmation(response.order ?? null);
            setMessages((currentMessages) => [
                ...currentMessages,
                createMessage('bot', response.reply, { products: response.products ?? [] }),
            ]);
        } catch (error) {
            const detail =
                error instanceof Error ? error.message : 'Could not reach the backend.';

            setMessages((currentMessages) => [
                ...currentMessages,
                createMessage('bot', detail),
            ]);
        } finally {
            setIsSending(false);
        }
    }

    async function handleSubmit(event) {
        event.preventDefault();

        const trimmedDraft = draft.trim();

        if (!trimmedDraft || isSending) {
            return;
        }

        setDraft('');
        await sendAgentRequest({ message: trimmedDraft });
    }

    function handleShowMore() {
        void sendAgentRequest({ message: 'Show me more options' });
    }

    function handleAddToOrder(product) {
        void sendAgentRequest({
            message: `Add ${product.name} to my pickup order.`,
            action: {
                type: 'add_to_cart',
                product_id: product.product_id,
                quantity: 1,
            },
        });
    }

    function handleQuantityChange(item, nextQuantity) {
        if (nextQuantity < 1) {
            handleRemoveItem(item);
            return;
        }

        void sendAgentRequest({
            message: `Set ${item.name} quantity to ${nextQuantity}.`,
            action: {
                type: 'update_quantity',
                product_id: item.product_id,
                quantity: nextQuantity,
            },
        });
    }

    function handleRemoveItem(item) {
        void sendAgentRequest({
            message: `Remove ${item.name} from my pickup order.`,
            action: {
                type: 'remove_from_cart',
                product_id: item.product_id,
            },
        });
    }

    async function handlePrepareBooking(event) {
        event.preventDefault();

        if (cart.items.length === 0 || !pickupDate || isSending) {
            return;
        }

        await sendAgentRequest({
            message: `Prepare pickup for ${pickupDate}.`,
            action: {
                type: 'prepare_booking',
                pickup_date: pickupDate,
            },
        });
    }

    function handleConfirmBooking() {
        void sendAgentRequest({
            message: 'Confirm the pending pickup booking.',
            action: {
                type: 'confirm_booking',
            },
        });
    }

    const latestBotMessageId = [...messages].reverse().find((message) => message.role === 'bot')?.id;

    return (
        <main className="app-shell">
            <section className="chat-card" aria-label="Candy ordering chat">
                <div className="hero-copy">
                    <p className="eyebrow">Candy Shop Bot</p>
                    <h1>Order candy through chat.</h1>
                    <p className="subcopy">
                        Search the catalog, adjust your pickup cart, and confirm booking through one agentic flow.
                    </p>
                </div>

                <div className="conversation-workspace">
                    <div
                        className="message-panel"
                        role="log"
                        aria-live="polite"
                        aria-busy={isSending}
                    >
                        {messages.map((message) => (
                            <article
                                key={message.id}
                                className={`bubble bubble-${message.role}`}
                                aria-label={`${message.role} message`}
                            >
                                <span className="bubble-role">
                                    {message.role === 'bot' ? 'Bot' : 'You'}
                                </span>
                                <MessageContent
                                    message={message}
                                    onAddToOrder={handleAddToOrder}
                                    onShowMore={handleShowMore}
                                    canShowMore={
                                        !isSending &&
                                        message.id === latestBotMessageId &&
                                        message.products.length > 0
                                    }
                                    disabled={isSending}
                                />
                            </article>
                        ))}

                        {isSending ? (
                            <article
                                className="bubble bubble-bot bubble-thinking"
                                aria-label="assistant is thinking"
                            >
                                <span className="bubble-role">Bot</span>
                                <div className="thinking-indicator" aria-hidden="true">
                                    <span className="thinking-dot" />
                                    <span className="thinking-dot" />
                                    <span className="thinking-dot" />
                                </div>
                            </article>
                        ) : null}
                        <div ref={messageEndRef} aria-hidden="true" />
                    </div>

                    <OrderPanel
                        cart={cart}
                        pickupDate={pickupDate}
                        pendingBooking={pendingBooking}
                        orderConfirmation={orderConfirmation}
                        isBusy={isSending}
                        onPickupDateChange={setPickupDate}
                        onQuantityChange={handleQuantityChange}
                        onRemoveItem={handleRemoveItem}
                        onPrepareBooking={handlePrepareBooking}
                        onConfirmBooking={handleConfirmBooking}
                    />
                </div>

                <form className="composer" onSubmit={handleSubmit}>
                    <label className="sr-only" htmlFor="chat-input">
                        Type a message
                    </label>
                    <input
                        id="chat-input"
                        name="chat"
                        type="text"
                        value={draft}
                        onChange={(event) => setDraft(event.target.value)}
                        placeholder="Ask for gummies, caramel, or anything else"
                        autoComplete="off"
                        disabled={isSending}
                    />
                    <button type="submit" disabled={!draft.trim() || isSending}>
                        {isSending ? 'Sending...' : 'Send'}
                    </button>
                </form>
            </section>
        </main>
    );
}

export default App;
