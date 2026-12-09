import { useEffect, useRef, useState } from 'react';

import { requestChatReply, requestPickupOrder } from './api';

const initialMessages = [
    {
        id: 1,
        role: 'bot',
        content: 'Candy Counter is ready. Ask for candy and I will send your message to the backend model.',
        includeInHistory: false,
    },
];

let nextMessageId = 2;

function getTodayDateInputValue() {
    return new Date().toISOString().slice(0, 10);
}

function createMessage(role, content, options = {}) {
    return {
        id: nextMessageId++,
        role,
        content,
        includeInHistory: options.includeInHistory ?? true,
    };
}

function toChatHistory(messages) {
    return messages
        .filter((message) => message.includeInHistory)
        .map((message) => ({
            role: message.role === 'bot' ? 'assistant' : 'user',
            content: message.content,
        }));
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

function splitNumberedRecommendations(content) {
    return content
        .split(/(?=\s*\d+\.\s+\*\*)/g)
        .map((part) => part.trim())
        .filter(Boolean);
}

function splitRecommendationClosing(recommendations) {
    const closingPattern = /\s+(?=(?:All of these|Do any|Would you|Which one|Let me know)\b)/i;
    const lastRecommendation = recommendations.at(-1);

    if (!lastRecommendation) {
        return { recommendations, closing: '' };
    }

    const [recommendation, ...closingParts] = lastRecommendation.split(closingPattern);

    if (closingParts.length === 0) {
        return { recommendations, closing: '' };
    }

    return {
        recommendations: [...recommendations.slice(0, -1), recommendation.trim()],
        closing: closingParts.join(' ').trim(),
    };
}

function parseProductBlock(block) {
    return block
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .reduce((product, line) => {
            const separatorIndex = line.indexOf(':');

            if (separatorIndex === -1) {
                return product;
            }

            const key = line
                .slice(0, separatorIndex)
                .trim()
                .toLowerCase()
                .replace(/\s+/g, '_');
            const value = line.slice(separatorIndex + 1).trim();

            return {
                ...product,
                [key]: value,
            };
        }, {});
}

function parseProductBlocks(content) {
    const productPattern = /\[PRODUCT\]([\s\S]*?)\[\/PRODUCT\]/g;
    const products = [];
    let intro = '';
    let closing = '';
    let lastBlockEnd = 0;
    let match = productPattern.exec(content);

    while (match) {
        if (products.length === 0) {
            intro = content.slice(0, match.index);
        }

        products.push(parseProductBlock(match[1]));
        lastBlockEnd = productPattern.lastIndex;
        match = productPattern.exec(content);
    }

    if (products.length > 0) {
        closing = content.slice(lastBlockEnd);
    }

    return {
        products: products.filter((product) => product.name),
        intro: intro.replace(/\s+/g, ' ').trim(),
        closing: closing.replace(/\s+/g, ' ').trim(),
    };
}

function normalizeUnknown(value) {
    if (!value || value.toLowerCase() === 'unknown') {
        return null;
    }

    return value;
}

function ProductCard({ product, onAddToOrder }) {
    const brand = normalizeUnknown(product.brand);
    const price = normalizeUnknown(product.price);
    const stock = normalizeUnknown(product.stock);
    const aisle = normalizeUnknown(product.aisle);
    const pickup = normalizeUnknown(product.pickup);
    const availableToday = normalizeUnknown(product.available_today);
    const made = normalizeUnknown(product.made);
    const nextPickup = normalizeUnknown(product.next_pickup);
    const allergens = normalizeUnknown(product.allergens);
    const canPickup = pickup?.toLowerCase() === 'yes';

    return (
        <article className="product-card">
            <div className="product-card-header">
                <div>
                    <h3>{product.name}</h3>
                    {brand ? <p>{brand}</p> : null}
                </div>
                {price ? <span className="product-price">{price}</span> : null}
            </div>

            <dl className="product-facts">
                {stock ? (
                    <div>
                        <dt>Stock</dt>
                        <dd>{stock}</dd>
                    </div>
                ) : null}
                {aisle ? (
                    <div>
                        <dt>Aisle</dt>
                        <dd>{aisle}</dd>
                    </div>
                ) : null}
                {pickup ? (
                    <div>
                        <dt>Pickup</dt>
                        <dd>{pickup}</dd>
                    </div>
                ) : null}
                {availableToday ? (
                    <div>
                        <dt>Today</dt>
                        <dd>{availableToday}</dd>
                    </div>
                ) : null}
                {made ? (
                    <div>
                        <dt>Made</dt>
                        <dd>{made}</dd>
                    </div>
                ) : null}
                {nextPickup ? (
                    <div>
                        <dt>Next</dt>
                        <dd>{nextPickup}</dd>
                    </div>
                ) : null}
            </dl>

            {allergens ? <p className="product-allergens">Allergens: {allergens}</p> : null}

            <button
                className="product-add-button"
                type="button"
                onClick={() => onAddToOrder(product)}
                disabled={!canPickup}
            >
                {canPickup ? 'Add to pickup order' : 'Pickup unavailable'}
            </button>
        </article>
    );
}

function ProductCards({ products, onAddToOrder }) {
    return (
        <div className="product-grid">
            {products.map((product, index) => (
                <ProductCard
                    key={`${product.name}-${index}`}
                    product={product}
                    onAddToOrder={onAddToOrder}
                />
            ))}
        </div>
    );
}

function renderBotContent(content, onAddToOrder, onShowMore, canShowMore) {
    const { products, intro, closing } = parseProductBlocks(content);

    if (products.length > 0) {
        return (
            <div className="bot-response">
                {intro ? <p>{renderInlineText(intro)}</p> : null}
                <ProductCards products={products} onAddToOrder={onAddToOrder} />
                {closing ? <p>{renderInlineText(closing)}</p> : null}
                {canShowMore ? (
                    <button className="more-options-button" type="button" onClick={onShowMore}>
                        Show more options
                    </button>
                ) : null}
            </div>
        );
    }

    const parts = splitNumberedRecommendations(content);
    const fallbackIntro = parts[0]?.match(/^\d+\.\s+\*\*/) ? '' : parts.shift();
    const rawRecommendations = parts
        .map((part) => part.replace(/^\d+\.\s+/, '').trim())
        .filter(Boolean);
    const { recommendations, closing: fallbackClosing } =
        splitRecommendationClosing(rawRecommendations);

    if (recommendations.length === 0) {
        return <p>{renderInlineText(content)}</p>;
    }

    return (
        <div className="bot-response">
            {fallbackIntro ? <p>{renderInlineText(fallbackIntro)}</p> : null}
            <ol className="recommendation-list">
                {recommendations.map((recommendation, index) => (
                    <li key={`${recommendation}-${index}`}>
                        {renderInlineText(recommendation)}
                    </li>
                ))}
            </ol>
            {fallbackClosing ? <p>{renderInlineText(fallbackClosing)}</p> : null}
        </div>
    );
}

function MessageContent({ message, onAddToOrder, onShowMore, canShowMore }) {
    if (message.role === 'bot') {
        return renderBotContent(message.content, onAddToOrder, onShowMore, canShowMore);
    }

    return <p>{message.content}</p>;
}

function OrderPanel({
    items,
    pickupDate,
    orderError,
    orderConfirmation,
    isOrdering,
    onPickupDateChange,
    onQuantityChange,
    onRemoveItem,
    onSubmitOrder,
}) {
    const itemCount = items.reduce((total, item) => total + item.quantity, 0);

    return (
        <aside className="order-panel" aria-label="Pickup order">
            <div className="order-panel-header">
                <p className="eyebrow">Pickup Order</p>
                <h2>{itemCount ? `${itemCount} item${itemCount === 1 ? '' : 's'}` : 'No items'}</h2>
            </div>

            <div className="order-items">
                {items.length === 0 ? (
                    <p className="order-empty">Add pickup-ready products from the chat.</p>
                ) : (
                    items.map((item) => (
                        <article className="order-item" key={item.productId}>
                            <div>
                                <h3>{item.name}</h3>
                                {item.price ? <p>{item.price}</p> : null}
                            </div>
                            <div className="quantity-control" aria-label={`${item.name} quantity`}>
                                <button
                                    type="button"
                                    onClick={() => onQuantityChange(item.productId, item.quantity - 1)}
                                >
                                    -
                                </button>
                                <span>{item.quantity}</span>
                                <button
                                    type="button"
                                    onClick={() => onQuantityChange(item.productId, item.quantity + 1)}
                                >
                                    +
                                </button>
                            </div>
                            <button
                                className="remove-item-button"
                                type="button"
                                onClick={() => onRemoveItem(item.productId)}
                            >
                                Remove
                            </button>
                        </article>
                    ))
                )}
            </div>

            <form className="pickup-form" onSubmit={onSubmitOrder}>
                <label htmlFor="pickup-date">Pickup date</label>
                <input
                    id="pickup-date"
                    type="date"
                    min={getTodayDateInputValue()}
                    value={pickupDate}
                    onChange={(event) => onPickupDateChange(event.target.value)}
                />
                <button type="submit" disabled={items.length === 0 || !pickupDate || isOrdering}>
                    {isOrdering ? 'Booking...' : 'Book pickup'}
                </button>
            </form>

            {orderError ? <p className="order-status order-status-error">{orderError}</p> : null}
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
    const [orderItems, setOrderItems] = useState([]);
    const [pickupDate, setPickupDate] = useState(getTodayDateInputValue());
    const [isOrdering, setIsOrdering] = useState(false);
    const [orderError, setOrderError] = useState('');
    const [orderConfirmation, setOrderConfirmation] = useState(null);
    const messageEndRef = useRef(null);

    useEffect(() => {
        messageEndRef.current?.scrollIntoView({ block: 'end' });
    }, [messages, isSending]);

    async function sendMessage(messageText) {
        const trimmedMessage = messageText.trim();

        if (!trimmedMessage || isSending) {
            return;
        }

        const userMessage = createMessage('user', trimmedMessage);
        const history = toChatHistory(messages);

        setIsSending(true);
        setMessages((currentMessages) => [...currentMessages, userMessage]);

        try {
            const response = await requestChatReply({
                message: trimmedMessage,
                history,
            });

            setMessages((currentMessages) => [
                ...currentMessages,
                createMessage('bot', response.reply),
            ]);
        } catch (error) {
            const detail =
                error instanceof Error ? error.message : 'Could not reach the backend.';

            setMessages((currentMessages) => [
                ...currentMessages,
                createMessage('bot', detail, { includeInHistory: false }),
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
        await sendMessage(trimmedDraft);
    }

    function handleShowMore() {
        void sendMessage('Show me more options');
    }

    function handleAddToOrder(product) {
        const productId = product.product_id || product.name;

        setOrderError('');
        setOrderConfirmation(null);
        setOrderItems((currentItems) => {
            const existingItem = currentItems.find((item) => item.productId === productId);

            if (existingItem) {
                return currentItems.map((item) =>
                    item.productId === productId
                        ? { ...item, quantity: Math.min(item.quantity + 1, 99) }
                        : item,
                );
            }

            return [
                ...currentItems,
                {
                    productId,
                    name: product.name,
                    price: normalizeUnknown(product.price),
                    quantity: 1,
                },
            ];
        });
    }

    function handleQuantityChange(productId, nextQuantity) {
        setOrderError('');
        setOrderConfirmation(null);

        if (nextQuantity < 1) {
            setOrderItems((currentItems) =>
                currentItems.filter((item) => item.productId !== productId),
            );
            return;
        }

        setOrderItems((currentItems) =>
            currentItems.map((item) =>
                item.productId === productId
                    ? { ...item, quantity: Math.min(nextQuantity, 99) }
                    : item,
            ),
        );
    }

    function handleRemoveItem(productId) {
        setOrderError('');
        setOrderConfirmation(null);
        setOrderItems((currentItems) =>
            currentItems.filter((item) => item.productId !== productId),
        );
    }

    async function handleOrderSubmit(event) {
        event.preventDefault();

        if (orderItems.length === 0 || !pickupDate || isOrdering) {
            return;
        }

        setIsOrdering(true);
        setOrderError('');
        setOrderConfirmation(null);

        try {
            const response = await requestPickupOrder({
                pickup_date: pickupDate,
                items: orderItems.map((item) => ({
                    product_id: item.productId,
                    name: item.name,
                    quantity: item.quantity,
                })),
            });

            setOrderConfirmation(response);
            setOrderItems([]);
        } catch (error) {
            setOrderError(
                error instanceof Error ? error.message : 'The order could not be booked right now.',
            );
        } finally {
            setIsOrdering(false);
        }
    }

    const latestHistoryBotMessageId = [...messages]
        .reverse()
        .find((message) => message.role === 'bot' && message.includeInHistory)?.id;

    return (
        <main className="app-shell">
            <section className="chat-card" aria-label="Candy ordering chat">
                <div className="hero-copy">
                    <p className="eyebrow">Candy Shop Bot</p>
                    <h1>Order candy through chat.</h1>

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
                                        !isSending && message.id === latestHistoryBotMessageId
                                    }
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
                        items={orderItems}
                        pickupDate={pickupDate}
                        orderError={orderError}
                        orderConfirmation={orderConfirmation}
                        isOrdering={isOrdering}
                        onPickupDateChange={setPickupDate}
                        onQuantityChange={handleQuantityChange}
                        onRemoveItem={handleRemoveItem}
                        onSubmitOrder={handleOrderSubmit}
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
