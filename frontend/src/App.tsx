import { Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { AnswerPage } from "./pages/AnswerPage";
import { AskPage } from "./pages/AskPage";
import { HistoryPage } from "./pages/HistoryPage";
import { LoginPage, SignupPage } from "./pages/AuthPages";
import { NotFoundPage } from "./pages/NotFoundPage";
import { SharedAnswerPage } from "./pages/SharedAnswerPage";
import { StatusPage } from "./pages/StatusPage";

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<AskPage />} />
        <Route path="login" element={<LoginPage />} />
        <Route path="signup" element={<SignupPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="answers/:answerId" element={<AnswerPage />} />
        <Route path="a/:slug" element={<SharedAnswerPage />} />
        <Route path="status" element={<StatusPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
