select
    indexname,
    indexdef
from pg_indexes
where schemaname = 'public'
  and tablename = 'candy_embeddings'
order by indexname;
