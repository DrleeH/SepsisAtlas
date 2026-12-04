import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import App from "./App";
import { BrowseList, DatasetPage } from "./pages/Browse";
import Download from "./pages/Download";
import Help from "./pages/Help";
import Meta from "./pages/Meta";
import Home from "./pages/Home";
import Assistant from "./pages/Assistant";
import GeneOverview from "./pages/GeneOverview";
import Search from "./pages/Search";
import TextMining from "./pages/TextMining";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<App />}>
          <Route path="/" element={<Home />} />
          <Route path="/assistant" element={<Assistant />} />
          <Route path="/search" element={<Search />} />
          <Route path="/query" element={<Navigate to="/assistant" replace />} />
          <Route path="/ask" element={<Navigate to="/assistant" replace />} />
          <Route path="/gene" element={<GeneOverview />} />
          <Route path="/meta" element={<Meta />} />
          <Route path="/textmining" element={<TextMining />} />
          <Route path="/browse" element={<BrowseList />} />
          <Route path="/browse/:accession" element={<DatasetPage />} />
          <Route path="/download" element={<Download />} />
          <Route path="/help" element={<Help />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>
);
