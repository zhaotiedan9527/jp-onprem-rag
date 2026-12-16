import ChatPage from "./ChatPage";

// 页面要登录后才显示（AuthGate），服务器预渲染时不渲染它 → 告诉 Next.js 不用检查「即时导航」
// （instant 只能写在服务器组件里，所以页面本体放在 ChatPage.tsx）
export const instant = false;

export default function Page() {
  return <ChatPage />;
}
