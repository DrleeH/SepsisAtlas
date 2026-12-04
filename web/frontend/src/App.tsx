import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { DOWNLOADS_ENABLED } from "./api";
import SiteFooter from "./components/SiteFooter";

export default function App() {
  const loc = useLocation();
  const nav = useNavigate();

  return (
    <div className={loc.pathname === "/assistant" ? "shell ask-shell" : "shell"}>
      <header className="topbar">
        <button type="button" className="brand" onClick={() => nav("/")}>
          <span className="brand-mark">
            <img src="/schematics/mark.png" alt="" />
          </span>
          <strong>Sepsis Atlas</strong>
        </button>
        <nav className="top-nav">
          <NavLink to="/" end className={({ isActive }) => (isActive ? "on" : "")}>
            Home
          </NavLink>
          <NavLink to="/assistant" className={({ isActive }) => (isActive ? "on" : "")}>
            AI Assistant
          </NavLink>
          <NavLink
            to="/search"
            className={({ isActive }) => (isActive || loc.pathname.startsWith("/gene") ? "on" : "")}
          >
            Search
          </NavLink>
          <NavLink to="/meta" className={({ isActive }) => (isActive ? "on" : "")}>
            Meta-analysis
          </NavLink>
          <NavLink to="/browse" className={({ isActive }) => (isActive ? "on" : "")}>
            Browse
          </NavLink>
          {DOWNLOADS_ENABLED ? (
            <NavLink to="/download" className={({ isActive }) => (isActive ? "on" : "")}>
              Download
            </NavLink>
          ) : null}
          <NavLink to="/help" className={({ isActive }) => (isActive ? "on" : "")}>
            Help
          </NavLink>
        </nav>
      </header>
      <div className="stage">
        <main className="page">
          <Outlet />
        </main>
      </div>
      <SiteFooter />
    </div>
  );
}
