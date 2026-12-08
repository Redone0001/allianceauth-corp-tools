import { useEffect, useRef } from "react";
import { useLocation } from "react-router";

export default function AuditPageAccess() {
  const { pathname } = useLocation();
  const lastPath = useRef(pathname);

  useEffect(() => {
    // Django logs the initial page load. Report later page changes without fetching HTML.
    if (pathname === lastPath.current) return;
    lastPath.current = pathname;

    if (pathname.startsWith("/audit/r/")) {
      void fetch(pathname, { method: "HEAD", cache: "no-store", keepalive: true }).catch(
        () => undefined,
      );
    }
  }, [pathname]);

  return null;
}
