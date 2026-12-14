import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import { clearTaskSession } from "../services/taskSession";

export function LoginPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState("teacher");
  const [password, setPassword] = useState("dbgradex");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      await api.post("/ui/auth/login", null, { params: { username, password } });
      clearTaskSession("analyze");
      clearTaskSession("grade");
      navigate("/schema");
    } catch (err: any) {
      setError(err?.response?.data?.detail || "登录失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page centered">
      <div className="card login-card fade-in">
        <img src="/logo.jpg" alt="DB-GradeX" className="logo big" />
        <h2>数据库实训智能判卷系统</h2>
        <form onSubmit={onSubmit} className="form-grid">
          <div>
            <label>账号</label>
            <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="请输入账号" />
          </div>
          <div>
            <label>密码</label>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="请输入密码" />
          </div>
          <button type="submit" className="btn-lg" disabled={loading} style={{ marginTop: 6 }}>
            {loading ? "登录中..." : "Login"}
          </button>
        </form>
        {error && <p className="error" style={{ marginTop: 10, textAlign: "center" }}>{error}</p>}
      </div>
    </div>
  );
}
