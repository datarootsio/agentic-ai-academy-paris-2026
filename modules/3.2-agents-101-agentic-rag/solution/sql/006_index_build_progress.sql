select
    pid,
    datname,
    relid::regclass::text as table_name,
    index_relid::regclass::text as index_name,
    phase,
    lockers_total,
    lockers_done,
    blocks_total,
    blocks_done,
    tuples_total,
    tuples_done,
    partitions_total,
    partitions_done
from pg_stat_progress_create_index
where relid = 'public.candy_embeddings'::regclass
order by pid;
