import { Link, useLocation, useNavigate } from "react-router-dom";

const navSections = [
  {
    label: "系统",
    items: [
      { path: "/schema", label: "数据库理解" },
      { path: "/knowledge", label: "知识库" },
      { path: "/sql-playground", label: "SQL验证" },
    ],
  },
  {
    label: "试卷与答案",
    items: [
      { path: "/exam-upload", label: "上传试卷" },
      { path: "/reference-review", label: "审核参考答案" },
    ],
  },
  {
    label: "批改",
    items: [
      { path: "/answer-upload", label: "上传答卷" },
      { path: "/grading-log", label: "批改日志" },
    ],
  },
  {
    label: "结果与分析",
    items: [
      { path: "/results", label: "成绩总览" },
      { path: "/evaluation", label: "成绩分析" },
    ],
  },
];

export function NavShell({ children }: { children: React.ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <img src="/logo.jpg" alt="logo" className="logo" />
          <div>
            <h1>DB-GradeX</h1>
            <p>智能判卷系统</p>
          </div>
        </div>
        <nav>
          {navSections.map((section) => (
            <div key={section.label}>
              <div className="nav-section-label">{section.label}</div>
              {section.items.map((item) => (
                <Link
                  key={item.path}
                  to={item.path}
                  className={
                    location.pathname === item.path ||
                    (item.path === "/results" && location.pathname.startsWith("/student/"))
                      ? "nav-link active"
                      : "nav-link"
                  }
                >
                  {item.label}
                </Link>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-footer">
          <button className="btn-ghost btn-sm w-full" onClick={() => navigate("/")}>
            退出登录
          </button>
          <p style={{ marginTop: 6 }}>DB-GradeX v0.1.0</p>
        </div>
      </aside>
      <main className="content">{children}</main>
    </div>
  );
}
