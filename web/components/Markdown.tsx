// 评测汇总（Markdown）的简易渲染：只支持 标题 / 表格 / 列表 / **粗体**，够显示 summary_md 用
function Inline({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
        p.startsWith("**") && p.endsWith("**") ? <strong key={i}>{p.slice(2, -2)}</strong> : <span key={i}>{p}</span>,
      )}
    </>
  );
}

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

export default function Markdown({ text }: { text: string }) {
  const lines = text.split("\n");
  const out: React.ReactNode[] = [];
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (l.startsWith("|")) {
      const rows: string[] = [];
      while (i < lines.length && lines[i].startsWith("|")) rows.push(lines[i++]);
      i--;
      const [head, , ...body] = rows; // 第 2 行是 | --- | 分隔线
      out.push(
        <div key={i} className="my-3 overflow-x-auto">
          <table className="min-w-full border-collapse text-xs">
            <thead>
              <tr>
                {cells(head).map((c, j) => (
                  <th key={j} className="border border-slate-200 bg-slate-50 px-2 py-1 text-left font-medium whitespace-nowrap">
                    <Inline text={c} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {body.map((r, k) => (
                <tr key={k}>
                  {cells(r).map((c, j) => (
                    <td key={j} className="border border-slate-200 px-2 py-1 whitespace-nowrap">
                      <Inline text={c} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
    } else if (l.startsWith("## ")) out.push(<h3 key={i} className="mt-4 text-sm font-semibold">{l.slice(3)}</h3>);
    else if (l.startsWith("# ")) out.push(<h2 key={i} className="text-base font-semibold">{l.slice(2)}</h2>);
    else if (l.startsWith("- "))
      out.push(
        <p key={i} className="ml-3 text-sm before:mr-1 before:content-['•']">
          <Inline text={l.slice(2)} />
        </p>,
      );
    else if (l.trim()) out.push(<p key={i} className="text-sm text-slate-600"><Inline text={l} /></p>);
  }
  return <div>{out}</div>;
}
