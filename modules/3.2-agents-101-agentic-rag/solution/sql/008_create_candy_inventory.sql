create table if not exists public.candy_inventory (
    code text primary key,
    price_cents integer not null,
    stock_quantity integer not null,
    pickup_available boolean not null default true,
    aisle text,
    generated_at timestamptz not null default now(),
    constraint candy_inventory_price_non_negative check (price_cents >= 0),
    constraint candy_inventory_stock_non_negative check (stock_quantity >= 0)
);
