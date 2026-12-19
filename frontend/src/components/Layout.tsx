import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../lib/auth";
import {
  BrandMark,
  IconActivity,
  IconChevronDown,
  IconHistory,
  IconLogIn,
  IconLogOut,
  IconMenu,
  IconMap,
  IconSparkle,
  IconUser,
} from "./icons";
import { Avatar, ButtonLink, Menu, type MenuItem } from "./ui";
import { WakeBanner } from "./WakeBanner";

function Brand() {
  return (
    <Link to="/" className="brand" aria-label="earth-agent home">
      <BrandMark size={30} />
      <span className="brand-name">earth-agent</span>
    </Link>
  );
}

function Footer() {
  return (
    <footer className="app-footer">
      <div className="app-footer-inner">
        <div className="footer-brand">
          <BrandMark size={22} />
          <span>earth-agent</span>
        </div>
        <div className="footer-text">
          <p>
            Numbers are computed from NASA Earth observation data (GPM IMERG, MERRA-2) by tested code, never by a
            language model. Every answer names its dataset, version and DOI.
          </p>
          <p>
            A free, non-commercial research tool. Daily rainfall values cover UTC days (05:30 to 05:30 IST). District
            boundaries: Local Government Directory, via BharatMaps.
          </p>
        </div>
      </div>
    </footer>
  );
}

/** The signed-in account dropdown, or sign-in / sign-up for a visitor. */
function AccountArea() {
  const { user, quota, loading } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();

  // Until the session check answers, show neither state: a visitor who is
  // signed in should not see "Create account" flash first.
  if (loading) return <div className="header-actions" aria-hidden="true" />;

  if (!user) {
    return (
      <div className="header-actions">
        <Link to="/login" className="header-link">
          Sign in
        </Link>
        <ButtonLink to="/signup" size="sm">
          Create account
        </ButtonLink>
      </div>
    );
  }

  const items: (MenuItem | "separator")[] = [
    { key: "ask", label: "Ask a question", icon: <IconSparkle size={18} />, onSelect: () => navigate("/"), current: pathname === "/" },
    {
      key: "history",
      label: "Your answers",
      icon: <IconHistory size={18} />,
      onSelect: () => navigate("/history"),
      current: pathname === "/history",
    },
    {
      key: "status",
      label: "Service status",
      icon: <IconActivity size={18} />,
      onSelect: () => navigate("/status"),
      current: pathname === "/status",
    },
    "separator",
    { key: "signout", label: "Sign out", icon: <IconLogOut size={18} />, onSelect: () => navigate("/logout"), tone: "danger" },
  ];

  return (
    <div className="header-actions">
      {quota && !quota.unlimited ? (
        <span className="quota-chip" title={`Resets ${new Date(quota.resets_at).toUTCString()}`}>
          <strong>{quota.remaining}</strong> answers left
        </span>
      ) : null}
      <Menu
        label="Account menu"
        trigger={
          <>
            <Avatar email={user.email} />
            <IconChevronDown size={16} className="menu-trigger-chevron" />
          </>
        }
        header={
          <div className="account-summary">
            <Avatar email={user.email} />
            <div>
              <p className="account-email" title={user.email}>
                {user.email}
              </p>
              <p className="account-plan">
                {quota && !quota.unlimited
                  ? `Free plan · ${quota.remaining} of ${quota.limit} answers left`
                  : "Free plan · unlimited answers"}
              </p>
            </div>
          </div>
        }
        items={items}
      />
    </div>
  );
}

/** Page links for a narrow screen, in the same custom dropdown. */
function MobileNav() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const items: MenuItem[] = [
    { key: "ask", label: "Ask", icon: <IconSparkle size={18} />, onSelect: () => navigate("/") },
    { key: "explore", label: "Explore", icon: <IconMap size={18} />, onSelect: () => navigate("/explore") },
    ...(user ? [{ key: "history", label: "History", icon: <IconHistory size={18} />, onSelect: () => navigate("/history") }] : []),
    { key: "status", label: "Status", icon: <IconActivity size={18} />, onSelect: () => navigate("/status") },
    ...(user
      ? []
      : [
          { key: "login", label: "Sign in", icon: <IconLogIn size={18} />, onSelect: () => navigate("/login") },
          { key: "signup", label: "Create account", icon: <IconUser size={18} />, onSelect: () => navigate("/signup") },
        ]),
  ];
  return <Menu className="mobile-nav" label="Open navigation" trigger={<IconMenu size={22} />} items={items} align="end" />;
}

export function Layout() {
  const { user } = useAuth();
  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="app-header">
        <div className="app-header-inner">
          <Brand />
          <nav className="nav" aria-label="Main">
            <NavLink to="/" end>
              Ask
            </NavLink>
            <NavLink to="/explore">Explore</NavLink>
            {user ? <NavLink to="/history">History</NavLink> : null}
            <NavLink to="/status">Status</NavLink>
          </nav>
          <AccountArea />
          <MobileNav />
        </div>
      </header>
      <main id="main" className="app-main">
        <WakeBanner />
        <Outlet />
      </main>
      <Footer />
    </div>
  );
}

/**
 * Sign in, create an account and sign out each get a page of their own:
 * a brand panel beside one focused form, without the app's navigation.
 */
export function AuthLayout() {
  return (
    <div className="auth-shell">
      <aside className="auth-aside" aria-hidden="true">
        <div className="auth-aside-inner">
          <div className="auth-aside-brand">
            <BrandMark size={36} />
            <span>earth-agent</span>
          </div>
          <div>
            <p className="auth-aside-title">Rainfall and temperature for every Indian district, with the receipts.</p>
            <ul className="auth-aside-points">
              <li>Computed from NASA satellite and reanalysis data by tested code</li>
              <li>Every answer cites its dataset, version and DOI</li>
              <li>A notebook that reproduces each number</li>
              <li>Refuses honestly instead of guessing</li>
            </ul>
          </div>
          <p className="auth-aside-foot">Free and non-commercial · GPM IMERG · MERRA-2</p>
        </div>
      </aside>
      <main id="main" className="auth-main">
        <div className="auth-top">
          <Brand />
          <Link to="/" className="header-link">
            Back to home
          </Link>
        </div>
        <div className="auth-content">
          <WakeBanner />
          <Outlet />
        </div>
      </main>
    </div>
  );
}
