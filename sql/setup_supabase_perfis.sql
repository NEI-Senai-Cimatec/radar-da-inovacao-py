-- ==============================================================================
-- RADAR DA INOVAÇÃO - SENAI CIMATEC
-- Script de Configuração de Perfis e Permissões 
-- ==============================================================================
-- Este script realiza 4 ações automáticas no seu banco de dados Supabase:
-- 1. Cria a tabela 'public.perfis' para controle de acesso (RBAC).
-- 2. Configura a segurança de acesso (Row Level Security - RLS).
-- 3. Cria um gatilho automático: qualquer novo usuário criado no Supabase Auth
--    será inserido automaticamente como 'leitor' na tabela perfis.
-- 4. Sincroniza retroativamente todos os usuários que você JÁ CRIOU, inserindo-os
--    na tabela perfis para você poder editar o cargo imediatamente.
-- ==============================================================================

-- 1. Cria a tabela pública de perfis vinculada à tabela nativa de autenticação
create table if not exists public.perfis (
  id uuid primary key references auth.users(id) on delete cascade,
  email text not null,
  cargo text not null default 'leitor',
  criado_em timestamp with time zone default timezone('utc'::text, now()) not null,
  atualizado_em timestamp with time zone default timezone('utc'::text, now()) not null
);

alter table public.perfis
  add column if not exists atualizado_em timestamp with time zone default timezone('utc'::text, now()) not null;

-- Comentários descritivos para identificação no Supabase Studio
comment on table public.perfis is 'Tabela de controle de acesso (RBAC) do Radar da Inovação';
comment on column public.perfis.cargo is 'Permissão de acesso: "leitor" (padrão), "diretoria", "superintendencia" ou "desenvolvedor" (apenas desenvolvedor controla o Painel do Desenvolvedor)';

-- 2. Habilita Row Level Security (RLS)
alter table public.perfis enable row level security;

-- Política de leitura: usuários autenticados podem consultar os perfis
drop policy if exists "Permitir leitura de perfis para autenticados" on public.perfis;
create policy "Permitir leitura de perfis para autenticados"
  on public.perfis
  for select
  to authenticated
  using (true);

-- 2b. Função auxiliar: verifica se o usuário autenticado possui cargo Desenvolvedor
create or replace function public.eh_desenvolvedor_radar()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.perfis
    where id = auth.uid()
      and lower(trim(cargo)) in ('desenvolvedor', 'desenvolvedores', 'desenvolvedora', 'dev', 'developer')
  );
$$;

revoke all on function public.eh_desenvolvedor_radar() from public;
grant execute on function public.eh_desenvolvedor_radar() to authenticated;

-- Política de atualização: apenas usuários com perfil Desenvolvedor podem alterar perfis via API
drop policy if exists "Desenvolvedores atualizam perfis" on public.perfis;
create policy "Desenvolvedores atualizam perfis"
  on public.perfis
  for update
  to authenticated
  using (public.eh_desenvolvedor_radar())
  with check (public.eh_desenvolvedor_radar());

-- 2c. Trilha de auditoria imutável das alterações de nível de acesso
create table if not exists public.perfis_audit_logs (
  id bigserial primary key,
  ator_id uuid references auth.users(id) on delete set null,
  ator_email text,
  alvo_user_id uuid not null,
  alvo_email text,
  cargo_anterior text,
  cargo_novo text not null,
  criado_em timestamp with time zone default timezone('utc'::text, now()) not null
);

create index if not exists idx_perfis_audit_criado
  on public.perfis_audit_logs (criado_em desc);

alter table public.perfis_audit_logs enable row level security;

drop policy if exists "Desenvolvedores leem auditoria de perfis" on public.perfis_audit_logs;
create policy "Desenvolvedores leem auditoria de perfis"
  on public.perfis_audit_logs
  for select
  to authenticated
  using (public.eh_desenvolvedor_radar());

-- 2d. Gatilhos de proteção contra escalonamento de privilégio e auditoria automática
create or replace function public.tocar_atualizado_em_perfis()
returns trigger
language plpgsql
as $$
begin
  new.atualizado_em = timezone('utc'::text, now());
  return new;
end;
$$;

drop trigger if exists trg_perfis_updated on public.perfis;
create trigger trg_perfis_updated
  before update on public.perfis
  for each row execute procedure public.tocar_atualizado_em_perfis();

create or replace function public.bloquear_alteracao_cargo_nao_dev()
returns trigger
language plpgsql
security definer
set search_path = public, auth
as $$
declare
  v_ator_email text;
  v_novo_cargo text := lower(trim(coalesce(new.cargo, '')));
begin
  if new.cargo is distinct from old.cargo then
    if auth.uid() is not null then
      if not public.eh_desenvolvedor_radar() then
        raise exception 'Apenas usuários com perfil Desenvolvedor podem alterar o nível de acesso.';
      end if;

      if new.id = auth.uid() and v_novo_cargo not in ('desenvolvedor', 'desenvolvedores', 'desenvolvedora', 'dev', 'developer') then
        raise exception 'Você não pode remover seu próprio acesso de desenvolvedor.';
      end if;

      select u.email::text into v_ator_email
      from auth.users u
      where u.id = auth.uid();
    else
      v_ator_email := 'supabase_studio';
    end if;

    insert into public.perfis_audit_logs (
      ator_id, ator_email, alvo_user_id, alvo_email, cargo_anterior, cargo_novo
    ) values (
      auth.uid(), v_ator_email, new.id, new.email, old.cargo, new.cargo
    );
  end if;

  return new;
end;
$$;

drop trigger if exists trg_bloquear_alteracao_cargo_nao_dev on public.perfis;
create trigger trg_bloquear_alteracao_cargo_nao_dev
  before update on public.perfis
  for each row execute procedure public.bloquear_alteracao_cargo_nao_dev();

-- 2e. RPCs do Painel do Desenvolvedor (equivalentes às do CIMATEC Connect)
create or replace function public.dev_listar_usuarios()
returns table (
  id uuid,
  email text,
  cargo text,
  criado_em timestamp with time zone,
  atualizado_em timestamp with time zone,
  ultimo_acesso_em timestamp with time zone
)
language plpgsql
security definer
set search_path = public, auth
as $$
begin
  if not public.eh_desenvolvedor_radar() then
    raise exception 'Acesso restrito a desenvolvedores.';
  end if;

  return query
  select
    p.id,
    p.email,
    p.cargo,
    p.criado_em,
    p.atualizado_em,
    u.last_sign_in_at as ultimo_acesso_em
  from public.perfis p
  left join auth.users u on u.id = p.id
  order by
    case
      when lower(trim(p.cargo)) in ('desenvolvedor', 'desenvolvedores', 'desenvolvedora', 'dev', 'developer') then 0
      else 1
    end,
    lower(p.email) asc;
end;
$$;

revoke all on function public.dev_listar_usuarios() from public;
grant execute on function public.dev_listar_usuarios() to authenticated;

create or replace function public.dev_atualizar_cargo_usuario(
  p_target_user_id uuid,
  p_novo_cargo text
)
returns table (
  id uuid,
  email text,
  cargo text,
  atualizado_em timestamp with time zone
)
language plpgsql
security definer
set search_path = public, auth
as $$
declare
  v_cargo text := lower(trim(coalesce(p_novo_cargo, '')));
begin
  if not public.eh_desenvolvedor_radar() then
    raise exception 'Acesso restrito a desenvolvedores.';
  end if;

  if v_cargo in ('usuario', 'user', 'viewer', 'pesquisador') then
    v_cargo := 'leitor';
  elsif v_cargo in ('dev', 'developer', 'desenvolvedores', 'desenvolvedora') then
    v_cargo := 'desenvolvedor';
  elsif v_cargo in ('diretor', 'diretora', 'admin', 'administrator', 'administrador', 'curador', 'coordenacao', 'coordenador', 'diretoria/dev') then
    v_cargo := 'diretoria';
  elsif v_cargo in ('superintendente') then
    v_cargo := 'superintendencia';
  end if;

  if v_cargo not in ('leitor', 'diretoria', 'superintendencia', 'desenvolvedor') then
    raise exception 'Nível de acesso inválido: %. Valores aceitos: leitor, diretoria, superintendencia, desenvolvedor.', p_novo_cargo;
  end if;

  if p_target_user_id = auth.uid() and v_cargo <> 'desenvolvedor' then
    raise exception 'Você não pode remover seu próprio acesso de desenvolvedor.';
  end if;

  return query
  update public.perfis as p
  set cargo = v_cargo
  where p.id = p_target_user_id
  returning p.id, p.email, p.cargo, p.atualizado_em;

  if not found then
    raise exception 'Usuário não encontrado na tabela public.perfis.';
  end if;
end;
$$;

revoke all on function public.dev_atualizar_cargo_usuario(uuid, text) from public;
grant execute on function public.dev_atualizar_cargo_usuario(uuid, text) to authenticated;

-- 3. Função e Gatilho (Trigger) para criar perfil automaticamente para novos usuários
create or replace function public.handle_new_user()
returns trigger as $$
begin
  insert into public.perfis (id, email, cargo)
  values (new.id, new.email, 'leitor')
  on conflict (id) do update set email = excluded.email;
  return new;
end;
$$ language plpgsql security definer;

-- Remove versão anterior do gatilho se existir e recria
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute procedure public.handle_new_user();

-- 4. Sincronização dos usuários existentes:
-- Insere todos os usuários já criados anteriormente no Supabase Auth na tabela 'perfis'
insert into public.perfis (id, email, cargo)
select id, email, 'leitor'
from auth.users
on conflict (id) do nothing;

-- 5. Promove o usuário desenvolvedor inicial pelo e-mail cadastrado
update public.perfis
set cargo = 'desenvolvedor'
where lower(email) = lower('felipe.dourado@fbter.org.br');

-- 6. Confirmação do resultado: exibe os perfis cadastrados
select id, email, cargo, criado_em, atualizado_em from public.perfis order by criado_em desc;
