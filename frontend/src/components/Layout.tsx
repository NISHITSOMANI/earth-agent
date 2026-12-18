import { Link, NavLink, Outlet } from "react-router-dom";

import { useAuth } from "../lib/auth";
import { Button } from "./ui";
import { WakeBanner } from "./WakeBanner";

export function Layout() {
  const { user, logout } = useAuth();
  return (
    <div className="app">
      <a className="visually-hidden" href="#main">
        Skip to content
      </a>
      <header className="app-header">
        <div className="app-header-inner">
          <Link to="/" className="brand">
            earth-agent
          </Link>
          <nav className="nav" aria-label="Main">
            <NavLink to="/" end>
              Ask
            </NavLink>
            {user ? <NavLink to="/history">History</NavLink> : null}
            <NavLink to="/status">Status</NavLink>
            {user ? (
              <Button variant="link" onClick={() => void logout()}>
                Sign out
              </Button>
            ) : (
              <NavLink to="/login">Sign in</NavLink>
            )}
          </nav>
        </div>
      </header>
      <main id="main" className="app-main">
        <WakeBanner />
        <Outlet />
      </main>
      <footer className="app-footer">
        <div className="app-footer-inner">
          <p>
            Numbers are computed from NASA Earth observation data (GPM IMERG, MERRA-2) by tested code,
            never by a language model. Every answer names its dataset, version and DOI.
          </p>
          <p>
            A free, non-commercial research tool. Daily rainfall values cover UTC days (05:30 to 05:30 IST).
            District boundaries: Local Government Directory, via BharatMaps.
          </p>
        </div>
      </footer>
    </div>
  );
}
