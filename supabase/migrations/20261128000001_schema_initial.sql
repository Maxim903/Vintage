-- Schéma transactionnel initial de Vintage Legal Intelligence.
-- Règle : RLS activée sur toutes les tables. Les utilisateurs n'accèdent qu'aux lignes
-- des tenants dont ils sont membres. Les écritures sensibles (abonnements, quotas,
-- événements Stripe, connexions OAuth) sont réservées au rôle service (routes serveur).

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Tenants et membres
-- ---------------------------------------------------------------------------
create table public.tenants (
  id uuid primary key default gen_random_uuid(),
  nom text not null check (length(nom) between 1 and 200),
  statut text not null default 'actif' check (statut in ('actif', 'resilie', 'supprime')),
  resilie_le timestamptz,
  cree_le timestamptz not null default now()
);

create table public.membres (
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null default 'membre' check (role in ('proprietaire', 'membre')),
  cree_le timestamptz not null default now(),
  primary key (tenant_id, user_id)
);
create index membres_user_idx on public.membres(user_id);

-- Fonctions d'appartenance : security definer pour éviter la récursion RLS sur membres.
create or replace function public.est_membre(t uuid)
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.membres m where m.tenant_id = t and m.user_id = auth.uid());
$$;

create or replace function public.est_proprietaire(t uuid)
returns boolean language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from public.membres m
    where m.tenant_id = t and m.user_id = auth.uid() and m.role = 'proprietaire'
  );
$$;

revoke all on function public.est_membre(uuid) from public;
revoke all on function public.est_proprietaire(uuid) from public;
grant execute on function public.est_membre(uuid) to authenticated;
grant execute on function public.est_proprietaire(uuid) to authenticated;

-- ---------------------------------------------------------------------------
-- Sites suivis
-- ---------------------------------------------------------------------------
create table public.sites (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  url_racine text not null check (url_racine ~ '^https?://'),
  sitemap_url text not null check (sitemap_url ~ '^https?://'),
  actif boolean not null default true,
  dernier_crawl_le timestamptz,
  cree_le timestamptz not null default now(),
  unique (tenant_id, url_racine)
);
create index sites_tenant_idx on public.sites(tenant_id);

-- ---------------------------------------------------------------------------
-- Statuts d'alerte (modifiés par l'utilisateur, recopiés dans BigQuery)
-- ---------------------------------------------------------------------------
create table public.alertes_statut (
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  alerte_id text not null,
  statut text not null default 'A_TRAITER'
    check (statut in ('A_TRAITER', 'TRAITEE', 'NON_PERTINENTE')),
  commentaire text check (length(commentaire) <= 2000),
  maj_par uuid references auth.users(id) on delete set null,
  maj_le timestamptz not null default now(),
  primary key (tenant_id, alerte_id)
);

-- ---------------------------------------------------------------------------
-- Facturation (écrite uniquement par le webhook Stripe côté serveur)
-- ---------------------------------------------------------------------------
create table public.clients_stripe (
  tenant_id uuid primary key references public.tenants(id) on delete cascade,
  stripe_customer_id text not null unique
);

create table public.abonnements (
  stripe_subscription_id text primary key,
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  site_id uuid references public.sites(id) on delete set null,
  statut text not null,
  prix_id text,
  quantite integer not null default 1,
  fin_periode timestamptz,
  annule_fin_periode boolean not null default false,
  evenement_stripe_cree integer not null default 0, -- horodatage de l'événement appliqué
  maj_le timestamptz not null default now()
);
create index abonnements_tenant_idx on public.abonnements(tenant_id);

create table public.evenements_stripe (
  event_id text primary key,
  type text not null,
  recu_le timestamptz not null default now(),
  traite_le timestamptz
);

-- ---------------------------------------------------------------------------
-- Quotas et consommation (vérifiés côté serveur)
-- ---------------------------------------------------------------------------
create table public.quotas (
  tenant_id uuid primary key references public.tenants(id) on delete cascade,
  sites_max integer not null default 1 check (sites_max >= 0),
  pages_max integer not null default 2000 check (pages_max >= 0),
  budget_llm_eur_mois numeric(10, 2) not null default 20 check (budget_llm_eur_mois >= 0)
);

create table public.consommation (
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  mois date not null,
  pages_suivies integer not null default 0,
  cout_llm_eur numeric(10, 4) not null default 0,
  primary key (tenant_id, mois)
);

-- ---------------------------------------------------------------------------
-- Connexions Search Console : le jeton chiffré est dans Secret Manager ;
-- seule sa référence est stockée ici.
-- ---------------------------------------------------------------------------
create table public.connexions_search_console (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.tenants(id) on delete cascade,
  site_id uuid not null references public.sites(id) on delete cascade,
  propriete_gsc text not null,
  compte_google text,
  secret_ref text not null,
  portee text not null default 'https://www.googleapis.com/auth/webmasters.readonly'
    check (portee = 'https://www.googleapis.com/auth/webmasters.readonly'),
  connecte_le timestamptz not null default now(),
  revoque_le timestamptz,
  unique (site_id)
);

-- ---------------------------------------------------------------------------
-- RLS
-- ---------------------------------------------------------------------------
alter table public.tenants enable row level security;
alter table public.membres enable row level security;
alter table public.sites enable row level security;
alter table public.alertes_statut enable row level security;
alter table public.clients_stripe enable row level security;
alter table public.abonnements enable row level security;
alter table public.evenements_stripe enable row level security;
alter table public.quotas enable row level security;
alter table public.consommation enable row level security;
alter table public.connexions_search_console enable row level security;

-- tenants : lecture par les membres ; renommage par le propriétaire.
create policy tenants_lecture on public.tenants for select to authenticated
  using (public.est_membre(id));
create policy tenants_maj on public.tenants for update to authenticated
  using (public.est_proprietaire(id)) with check (public.est_proprietaire(id));

-- membres : lecture des membres de ses tenants ; gestion par le propriétaire.
create policy membres_lecture on public.membres for select to authenticated
  using (public.est_membre(tenant_id));
create policy membres_gestion on public.membres for all to authenticated
  using (public.est_proprietaire(tenant_id)) with check (public.est_proprietaire(tenant_id));

-- sites : lecture et gestion par les membres (le quota est vérifié côté serveur).
create policy sites_membres on public.sites for all to authenticated
  using (public.est_membre(tenant_id)) with check (public.est_membre(tenant_id));

-- statuts d'alerte : lecture et écriture par les membres.
create policy alertes_statut_membres on public.alertes_statut for all to authenticated
  using (public.est_membre(tenant_id))
  with check (public.est_membre(tenant_id) and (maj_par is null or maj_par = auth.uid()));

-- facturation, quotas, consommation, connexions : lecture seule pour les membres.
create policy abonnements_lecture on public.abonnements for select to authenticated
  using (public.est_membre(tenant_id));
create policy quotas_lecture on public.quotas for select to authenticated
  using (public.est_membre(tenant_id));
create policy consommation_lecture on public.consommation for select to authenticated
  using (public.est_membre(tenant_id));
create policy connexions_lecture on public.connexions_search_console for select to authenticated
  using (public.est_membre(tenant_id));
-- clients_stripe et evenements_stripe : aucune politique => inaccessibles hors rôle service.

-- Privilèges de base (Supabase accorde déjà ces droits ; explicites pour les tests).
grant usage on schema public to authenticated, anon;
grant select, insert, update, delete on all tables in schema public to authenticated;
revoke all on all tables in schema public from anon;

-- Création d'un tenant par un utilisateur connecté : fonction contrôlée.
create or replace function public.creer_tenant(nom_tenant text)
returns uuid language plpgsql security definer set search_path = public as $$
declare t uuid;
begin
  if auth.uid() is null then
    raise exception 'non authentifié';
  end if;
  insert into public.tenants(nom) values (nom_tenant) returning id into t;
  insert into public.membres(tenant_id, user_id, role) values (t, auth.uid(), 'proprietaire');
  insert into public.quotas(tenant_id) values (t);
  return t;
end;
$$;
revoke all on function public.creer_tenant(text) from public;
grant execute on function public.creer_tenant(text) to authenticated;
