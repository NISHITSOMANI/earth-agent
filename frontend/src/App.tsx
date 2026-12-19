import { Navigate, Route, Routes } from "react-router-dom";

import { AuthLayout, Layout } from "./components/Layout";
import { AnswerPage } from "./pages/AnswerPage";
import { AskPage } from "./pages/AskPage";
import { DistrictPage } from "./pages/DistrictPage";
import { ExplorePage } from "./pages/ExplorePage";
import { LoginPage, LogoutPage, SignupPage } from "./pages/AuthPages";
import { HistoryPage } from "./pages/HistoryPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { QuestionPage } from "./pages/QuestionPage";
import { SharedAnswerPage } from "./pages/SharedAnswerPage";
import { StatusPage } from "./pages/StatusPage";

export function App() {
  return (
    <Routes>
      <Route element={<AuthLayout />}>
        <Route path="login" element={<LoginPage />} />
        <Route path="signup" element={<SignupPage />} />
        <Route path="logout" element={<LogoutPage />} />
      </Route>
      {/* The other names people type for the same pages. */}
      <Route path="signin" element={<Navigate to="/login" replace />} />
      <Route path="register" element={<Navigate to="/signup" replace />} />
      <Route path="signout" element={<Navigate to="/logout" replace />} />
      <Route element={<Layout />}>
        <Route index element={<AskPage />} />
        <Route path="questions/:jobId" element={<QuestionPage />} />
        <Route path="explore" element={<ExplorePage />} />
        <Route path="districts/*" element={<DistrictPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="answers/:answerId" element={<AnswerPage />} />
        <Route path="a/:slug" element={<SharedAnswerPage />} />
        <Route path="status" element={<StatusPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
