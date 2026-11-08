-- LOCAL disposable database ONLY (never a hosted project). Result summary in docs/backend/AI_INTEGRATION_PHASE3H4_2_LOCAL_DB_VALIDATION.md
-- H4.2 follow-up 2: scratch table with ONLY the production HNSW index definition, to measure namespace-filter starvation.
-- SYNTHETIC random vectors, LOCAL disposable database, everything (including the scratch table) rolls back.
\set ON_ERROR_STOP on
\pset pager off
begin;
create table public.h42_emb(namespace_id text not null, chunk_id text not null, embedding extensions.vector(768) not null);
insert into public.h42_emb
select ns, ns || g::text, (select array_agg(random() - 0.5) from generate_series(1, 768) s where g is not null)::extensions.vector(768)
from (values ('A', 1000), ('B', 9000)) v(ns, n), generate_series(1, n) g;
create index h42_emb_hnsw on public.h42_emb using hnsw (embedding extensions.vector_cosine_ops);
analyze public.h42_emb;
create temp table q as select g as qid,
  (select array_agg(random() - 0.5) from generate_series(1, 768) s where g is not null)::extensions.vector(768) as v
from generate_series(1, 10) g;
do $$
declare qr record; truth text[]; got text[]; mode text; ef int; tot int; rec numeric; used bigint; plan_line text; uses boolean;
begin
    foreach ef in array array[40, 200] loop
        foreach mode in array array['off', 'strict_order', 'relaxed_order'] loop
            tot := 0; rec := 0;
            used := coalesce(pg_stat_get_xact_numscans('public.h42_emb_hnsw'::regclass), 0);
            for qr in select * from q loop
                perform set_config('enable_indexscan', 'off', true); perform set_config('enable_seqscan', 'on', true);
                select array_agg(chunk_id order by d, chunk_id) into truth from
                  (select chunk_id, embedding operator(extensions.<=>) qr.v d from public.h42_emb where namespace_id = 'A' order by d, chunk_id limit 40) t;
                perform set_config('enable_indexscan', 'on', true); perform set_config('enable_seqscan', 'off', true);
                perform set_config('hnsw.iterative_scan', mode, true); perform set_config('hnsw.ef_search', ef::text, true);
                select array_agg(chunk_id) into got from
                  (select chunk_id from public.h42_emb where namespace_id = 'A' order by embedding operator(extensions.<=>) qr.v limit 40) t;
                tot := tot + coalesce(array_length(got, 1), 0);
                rec := rec + (select count(*) from unnest(coalesce(got, '{}')) x where x = any(truth))::numeric / 40;
            end loop;
            raise notice 'H42 scratch HNSW only, filter namespace=A (10%% of rows): iterative_scan=% ef_search=% -> avg results=% of 40, mean recall vs brute force=%, hnsw scans=%',
                mode, ef, round(tot / 10.0, 1), round(rec / 10, 3),
                coalesce(pg_stat_get_xact_numscans('public.h42_emb_hnsw'::regclass), 0) - used;
        end loop;
    end loop;
    -- Does the planner pick HNSW on its own (seqscan allowed)?
    perform set_config('enable_seqscan', 'on', true); perform set_config('enable_indexscan', 'on', true);
    uses := false;
    for plan_line in execute 'explain select chunk_id from public.h42_emb where namespace_id = ''A'' order by embedding operator(extensions.<=>) ' || quote_literal((select v from q where qid = 1)::text) || '::extensions.vector(768) limit 40' loop
        if plan_line like '%h42_emb_hnsw%' then uses := true; end if;
    end loop;
    raise notice 'H42 scratch, default planner settings, namespace filter 10%%: plan uses HNSW = %', uses;
    uses := false;
    for plan_line in execute 'explain select chunk_id from public.h42_emb order by embedding operator(extensions.<=>) ' || quote_literal((select v from q where qid = 1)::text) || '::extensions.vector(768) limit 40' loop
        if plan_line like '%h42_emb_hnsw%' then uses := true; end if;
    end loop;
    raise notice 'H42 scratch, default planner settings, NO filter (positive control): plan uses HNSW = %', uses;
end $$;
rollback;
