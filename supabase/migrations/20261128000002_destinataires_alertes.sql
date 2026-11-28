-- Destinataires des e-mails d'alerte : membres des tenants actifs.
-- Réservé au rôle service (job d'alertes) : les adresses ne sont jamais exposées
-- aux autres utilisateurs ni aux autres tenants.
create or replace function public.destinataires_alertes()
returns table (tenant_id uuid, email text)
language sql stable security definer set search_path = public, auth as $$
  select m.tenant_id, u.email::text
  from public.membres m
  join public.tenants t on t.id = m.tenant_id and t.statut = 'actif'
  join auth.users u on u.id = m.user_id
  where u.email is not null;
$$;

revoke all on function public.destinataires_alertes() from public;
revoke all on function public.destinataires_alertes() from anon, authenticated;
grant execute on function public.destinataires_alertes() to service_role;
