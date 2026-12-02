import type { SavedRun } from '../../services/project-api/store';

type FitQuality = {
  ranking: string;
  test_status: string;
  test_detail: string;
  coverage: string;
  limits: string[];
};

export default function ResultExplanations({ run }: { run: SavedRun }) {
  const quality = run.result.fit_quality as FitQuality | undefined;
  const assumptions = Array.isArray(run.assumptions) ? run.assumptions as string[] : [];

  return <>
    {!!run.result.notices?.length && <details>
      <summary>Calculation notes ({run.result.notices.length})</summary>
      {run.result.notices.map((note, index) => <p key={index}>{note}</p>)}
    </details>}
    {quality && <details>
      <summary>Fit assessment</summary>
      <p>{quality.ranking}</p>
      <p><strong>{quality.test_status}</strong></p>
      <p>{quality.test_detail}</p>
      <p>{quality.coverage}</p>
      {quality.limits.map((text, index) => <p key={index}>{text}</p>)}
    </details>}
    {!!assumptions.length && <details>
      <summary>Model assumptions</summary>
      {assumptions.map((text, index) => <p key={index}>{text}</p>)}
    </details>}
    <details className="result-details">
      <summary>Saved inputs and provenance</summary>
      <pre>{JSON.stringify({
        settings: run.settings,
        dependencies: run.dependencies,
        provenance: run.result.build_provenance,
      }, null, 2)}</pre>
    </details>
  </>;
}
