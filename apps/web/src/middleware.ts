import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

const PUBLIQUES = ["/connexion", "/auth/callback"];

/** Rafraîchit la session Supabase et protège les écrans de l'application. */
export async function middleware(request: NextRequest) {
  // Mode démonstration local (jamais en production) : pas de session requise.
  if (process.env.NODE_ENV === "development" && process.env.VLI_DEMO === "1") {
    return NextResponse.next({ request });
  }
  let response = NextResponse.next({ request });
  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    {
      cookies: {
        getAll: () => request.cookies.getAll(),
        setAll: (aEcrire) => {
          aEcrire.forEach(({ name, value }) => request.cookies.set(name, value));
          response = NextResponse.next({ request });
          aEcrire.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
        },
      },
    },
  );
  const {
    data: { user },
  } = await supabase.auth.getUser();
  const chemin = request.nextUrl.pathname;
  if (!user && !PUBLIQUES.some((p) => chemin.startsWith(p)) && !chemin.startsWith("/api/stripe")) {
    const url = request.nextUrl.clone();
    url.pathname = "/connexion";
    return NextResponse.redirect(url);
  }
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
