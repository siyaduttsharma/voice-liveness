import type { ModelInfo } from "../lib/types";

export function ModelCard({ model }: { model: ModelInfo | null }) {
  if (!model) return <div className="card"><div className="card-head"><h2 className="card-title">Model</h2></div><p className="empty">Loading…</p></div>;
  const imp = Object.entries(model.feature_importances).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const maxImp = imp[0]?.[1] ?? 1;
  const tr = model.metrics.tier_rates;
  return (
    <div className="card">
      <div className="card-head"><h2 className="card-title">Model</h2><span className="sub">{model.model_name.replace("_", " ")}, synthetic training data</span></div>
      <div className="model-stats">
        <div><span className="label">ROC-AUC</span><b className="mono">{model.metrics.roc_auc_human_vs_bot.toFixed(3)}</b></div>
        <div><span className="label">People passed</span><b className="mono">{(tr.human_pass_rate * 100).toFixed(1)}%</b></div>
        <div><span className="label">Bots blocked</span><b className="mono">{(tr.bot_block_rate * 100).toFixed(1)}%</b></div>
      </div>
      {imp.length > 0 && (
        <div className="imp">
          <span className="label">What the model weighs most</span>
          {imp.map(([k, v]) => (
            <div key={k} className="prob-row">
              <span className="mono">{k}</span>
              <div className="prob-track"><div className="prob-fill" style={{ width: `${(v / maxImp) * 100}%` }} /></div>
              <span className="mono">{v.toFixed(3)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
