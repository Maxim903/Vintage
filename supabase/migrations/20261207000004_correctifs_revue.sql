-- Correctifs issus de la revue de code.

-- 1. tenants : un utilisateur ne peut modifier que le nom de son organisation. Le statut
--    (actif / résilié) et la date de résiliation sont pilotés par le webhook Stripe et la
--    purge RGPD, jamais par l'utilisateur.
revoke update on public.tenants from authenticated;
grant update (nom) on public.tenants to authenticated;

-- 2. sites : l'adresse et le sitemap sont validés côté serveur à l'ajout puis figés ;
--    aucune modification directe (sinon un abonnement permettrait de crawler n'importe
--    quel domaine, sans validation ni contrôle de quota).
revoke update on public.sites from authenticated;

-- 3. Abonnement d'un site supprimé : l'événement Stripe est appliqué sans site au lieu
--    d'échouer indéfiniment (la résiliation doit toujours pouvoir être enregistrée).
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
    if exists (select 1 from public.sites where id = p_site) then
      raise exception 'site hors du tenant';
    end if;
    -- Site supprimé depuis le Checkout : l'abonnement reste appliqué, sans site.
    p_site := null;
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
