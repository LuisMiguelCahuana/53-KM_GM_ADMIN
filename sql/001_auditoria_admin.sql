-- KM_GLOBALMICHA ADMIN: auditoría de cambios de recorridos.
-- Ejecutar una sola vez en Supabase SQL Editor.
-- No modifica ni elimina los registros existentes.

create table if not exists public.auditoria_recorridos (
    id uuid primary key default gen_random_uuid(),
    recorrido_id uuid,
    accion text not null default 'UPDATE',
    usuario_id uuid,
    usuario_email text,
    datos_anteriores jsonb,
    datos_nuevos jsonb,
    created_at timestamptz not null default now()
);

create index if not exists idx_auditoria_recorrido_fecha
    on public.auditoria_recorridos (recorrido_id, created_at desc);

create index if not exists idx_auditoria_fecha
    on public.auditoria_recorridos (created_at desc);

alter table public.auditoria_recorridos enable row level security;

-- No se conceden permisos a anon/authenticated. El panel usa la service_role
-- únicamente después de validar correo/contraseña y rol administrador.

create or replace function public.audit_recorrido_admin()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.auditoria_recorridos (
        recorrido_id, accion, datos_anteriores, datos_nuevos
    ) values (
        old.id,
        'UPDATE',
        to_jsonb(old),
        to_jsonb(new)
    );
    return new;
end;
$$;

drop trigger if exists trg_audit_recorrido_admin on public.recorridos;
create trigger trg_audit_recorrido_admin
after update on public.recorridos
for each row
when (old is distinct from new)
execute function public.audit_recorrido_admin();
