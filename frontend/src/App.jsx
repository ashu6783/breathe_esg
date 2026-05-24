import React, { useEffect, useState } from "react";
import { Routes, Route, Link, Navigate, useLocation } from "react-router-dom";
import { api } from "./api.js";
import Login from "./pages/Login.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Upload from "./pages/Upload.jsx";

export default function App() {
  const [token, setToken] = useState(localStorage.getItem("token"));
  const [orgs, setOrgs] = useState([]);
  const [orgId, setOrgId] = useState(localStorage.getItem("orgId"));
  const loc = useLocation();

  useEffect(() => {
    if (!token) return;
    api.myOrgs().then((list) => {
      setOrgs(list);
      if (!orgId && list[0]) selectOrg(String(list[0].id));
    }).catch(() => logout());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  function onLogin(tok) {
    localStorage.setItem("token", tok);
    setToken(tok);
  }
  function selectOrg(id) {
    localStorage.setItem("orgId", id);
    setOrgId(id);
  }
  function logout() {
    localStorage.removeItem("token");
    localStorage.removeItem("orgId");
    setToken(null);
    setOrgId(null);
  }

  if (!token) return <Login onLogin={onLogin} />;

  const activeOrg = orgs.find((o) => String(o.id) === String(orgId));

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">Breathe ESG <span>· Ingestion Review</span></div>
        <nav>
          <Link className={loc.pathname === "/" ? "active" : ""} to="/">Review</Link>
          <Link className={loc.pathname === "/upload" ? "active" : ""} to="/upload">Upload</Link>
        </nav>
        <div className="orgswitch">
          {orgs.length > 0 && (
            <select value={orgId || ""} onChange={(e) => { selectOrg(e.target.value); window.location.reload(); }}>
              {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          )}
          <button className="ghost" onClick={logout}>Sign out</button>
        </div>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard org={activeOrg} />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </main>
    </div>
  );
}
