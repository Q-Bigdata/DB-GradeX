import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { NavShell } from "./components/NavShell";
import { AnswerUploadPage } from "./pages/AnswerUploadPage";
import { EvaluationPage } from "./pages/EvaluationPage";
import { ExamUploadPage } from "./pages/ExamUploadPage";
import { KnowledgeBasePage } from "./pages/KnowledgeBasePage";
import { LoginPage } from "./pages/LoginPage";
import { ReferenceReviewPage } from "./pages/ReferenceReviewPage";
import { ResultsOverviewPage } from "./pages/ResultsOverviewPage";
import { SchemaPage } from "./pages/SchemaPage";
import { SqlPlaygroundPage } from "./pages/SqlPlaygroundPage";
import { StudentDetailPage } from "./pages/StudentDetailPage";
import { GradingLogPage } from "./pages/GradingLogPage";

function RoutedPages() {
  return (
    <Routes>
      <Route path="/schema" element={<SchemaPage />} />
      <Route path="/knowledge" element={<KnowledgeBasePage />} />
      <Route path="/sql-playground" element={<SqlPlaygroundPage />} />
      <Route path="/exam-upload" element={<ExamUploadPage />} />
      <Route path="/reference-review" element={<ReferenceReviewPage />} />
      <Route path="/answer-upload" element={<AnswerUploadPage />} />
      <Route path="/results" element={<ResultsOverviewPage />} />
      <Route path="/student/:studentId" element={<StudentDetailPage />} />
      <Route path="/evaluation" element={<EvaluationPage />} />
      <Route path="/grading-log" element={<GradingLogPage />} />
      <Route path="*" element={<Navigate to="/schema" replace />} />
    </Routes>
  );
}

export default function App() {
  const location = useLocation();
  if (location.pathname === "/") return <LoginPage />;
  return <NavShell><RoutedPages /></NavShell>;
}
