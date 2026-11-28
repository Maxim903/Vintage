-- Facturation Stripe : application atomique et idempotente des événements de webhook.
-- Les fonctions sont réservées au rôle service (route serveur du webhook).

alter table public.abonnements
  alter column evenement_stripe_cree type bigint;

-- 1. Enregistre un événement reçu. Renvoie false s'il a déjà été traité (rejeu Stripe).
create or replace function public.stripe_recevoir_evenement(p_event_id text, p_type text)
returns boolean language plpgsql security definer set search_path = public as $$
declare deja timestamptz;
begin
  insert into public.evenements_stripe(event_id, type) values (p_event_id, p_type)
  on conflict (event_id) do nothing;
  select traite_le into deja from public.evenements_stripe where event_id = p_event_id;
  return deja is null;
end;
$$;

create or replace function public.stripe_marquer_traite(p_event_id text)
returns void language sql security definer set search_path = public as $$
  update public.evenements_stripe set traite_le = now()
  where event_id = p_event_id and traite_le is null;
$$;

-- 2. Associe le client Stripe au tenant (fin du Checkout).
create or replace function public.stripe_lier_client(p_tenant uuid, p_customer text)
returns void language sql security definer set search_path = public as $$
  insert into public.clients_stripe(tenant_id, stripe_customer_id) values (p_tenant, p_customer)
  on conflict (tenant_id) do update set stripe_customer_id = excluded.stripe_customer_id;
$$;

-- 3. Applique l'état d'un abonnement. Un événement plus ancien que l'état déjà appliqué
--    est ignoré (Stripe ne garantit pas l'ordre de livraison).
create or replace function public.stripe_appliquer_abonnement(
  p_subscription text,
  p_tenant uuid,
  p_site uuid,
  p_statut text,
  p_prix text,
  p_quantite integer,
  p_fin_periode timestamptz,
  p_annule_fin_periode boolean,
  p_evenement_cree bigint
) returns boolean language plpgsql security definer set search_path = public as $$
declare n integer;
begin
  if not exists (select 1 from public.tenants where id = p_tenant) then
    raise exception 'tenant inconnu';
  end if;
  if p_site is not null and not exists (
    select 1 from public.sites where id = p_site and tenant_id = p_tenant
  ) then
    raise exception 'site hors du tenant';
  end if;
  insert into public.abonnements as a (
    stripe_subscription_id, tenant_id, site_id, statut, prix_id, quantite,
    fin_periode, annule_fin_periode, evenement_stripe_cree, maj_le
  ) values (
    p_subscription, p_tenant, p_site, p_statut, p_prix, p_quantite,
    p_fin_periode, p_annule_fin_periode, p_evenement_cree, now()
  )
  on conflict (stripe_subscription_id) do update set
    statut = excluded.statut,
    prix_id = excluded.prix_id,
    quantite = excluded.quantite,
    site_id = coalesce(excluded.site_id, a.site_id),
    fin_periode = excluded.fin_periode,
    annule_fin_periode = excluded.annule_fin_periode,
    evenement_stripe_cree = excluded.evenement_stripe_cree,
    maj_le = now()
  where a.evenement_stripe_cree <= excluded.evenement_stripe_cree
    and a.tenant_id = excluded.tenant_id;
  get diagnostics n = row_count;

  -- Résiliation : plus aucun abonnement actif -> tenant résilié (purge RGPD planifiée).
  update public.tenants t set statut = 'resilie', resilie_le = now()
  where t.id = p_tenant and t.statut = 'actif'
    and not exists (
      select 1 from public.abonnements a
      where a.tenant_id = p_tenant and a.statut in ('active', 'trialing', 'past_due')
    )
    and exists (select 1 from public.abonnements a where a.tenant_id = p_tenant);
  -- Réabonnement : le tenant redevient actif.
  update public.tenants t set statut = 'actif', resilie_le = null
  where t.id = p_tenant and t.statut = 'resilie'
    and exists (
      select 1 from public.abonnements a
      where a.tenant_id = p_tenant and a.statut in ('active', 'trialing')
    );
  return n > 0;
end;
$$;

-- 4. Quota de sites : un site par abonnement actif, plus UN site « en attente » (pas encore
--    abonné), pour pouvoir lancer l'abonnement du site suivant. Jamais sous le quota de base.
--    Les sites non abonnés ne sont jamais crawlés (filtre côté job).
create or replace function public.sites_autorises(t uuid)
returns integer language sql stable security definer set search_path = public as $$
  select greatest(
    coalesce((select sites_max from public.quotas where tenant_id = t), 0),
    (select count(*)::integer from public.abonnements
     where tenant_id = t and statut in ('active', 'trialing', 'past_due')) + 1
  )
  where public.est_membre(t) or auth.uid() is null;
$$;

-- 5. Un membre ne peut pas dépasser le quota de sites (contrôle en base, en plus du serveur).
create or replace function public.controler_quota_sites()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  -- Écriture chez un autre tenant : on laisse la RLS refuser (sans révéler son quota).
  if auth.uid() is not null and not public.est_membre(new.tenant_id) then
    return new;
  end if;
  -- Verrou sur le tenant : deux ajouts simultanés sont sérialisés (pas de dépassement).
  perform 1 from public.tenants where id = new.tenant_id for update;
  if (select count(*) from public.sites where tenant_id = new.tenant_id)
     >= coalesce(public.sites_autorises(new.tenant_id), 0) then
    raise exception 'quota de sites atteint' using errcode = 'check_violation';
  end if;
  return new;
end;
$$;
create trigger sites_quota before insert on public.sites
  for each row execute function public.controler_quota_sites();

do $$
declare f text;
begin
  foreach f in array array[
    'stripe_recevoir_evenement(text,text)', 'stripe_marquer_traite(text)',
    'stripe_lier_client(uuid,text)',
    'stripe_appliquer_abonnement(text,uuid,uuid,text,text,integer,timestamptz,boolean,bigint)'
  ] loop
    execute format('revoke all on function public.%s from public, anon, authenticated', f);
    execute format('grant execute on function public.%s to service_role', f);
  end loop;
end $$;
revoke all on function public.sites_autorises(uuid) from public, anon;
grant execute on function public.sites_autorises(uuid) to authenticated, service_role;
