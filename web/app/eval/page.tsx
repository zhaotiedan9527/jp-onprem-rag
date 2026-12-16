import EvalPage from "./EvalPage";

// 只有 admin 登录后才显示（AuthGate），服务器预渲染时不渲染 → 跳过「即时导航」检查
export const instant = false;

export default function Page() {
  return <EvalPage />;
}
