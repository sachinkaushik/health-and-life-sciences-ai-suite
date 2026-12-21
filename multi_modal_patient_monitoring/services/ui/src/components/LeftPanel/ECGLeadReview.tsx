import { useState } from 'react';

interface LeadResult {
  rhythm: string;
  intervals_ms: { pr?: number | null; qrs_duration?: number | null; qt?: number | null };
  preview_mv?: [number, number][];
}

interface Props {
  analysis: { by_lead: Record<string, LeadResult>; display_lead: string; rhythm_counts?: Record<string, number> };
  filename: string;
  expanded: boolean;
  held: boolean;
  onHold: () => void;
  onResume: () => void;
}

const rhythmName = (rhythm: string) => rhythm === 'afib' ? 'AFib' : rhythm;

export default function ECGLeadReview({ analysis, filename, expanded, held, onHold, onResume }: Props) {
  const [selection, select] = useState('');
  const leads = Object.keys(analysis.by_lead);
  const active = leads.includes(selection) ? selection : analysis.display_lead;
  const result = analysis.by_lead[active];
  const counts = analysis.rhythm_counts ?? Object.values(analysis.by_lead).reduce<Record<string, number>>((acc, lead) => {
    acc[lead.rhythm] = (acc[lead.rhythm] ?? 0) + 1;
    return acc;
  }, {});
  const summary = Object.entries(counts).map(([label, count]) => `${count} of ${leads.length} ${rhythmName(label)}`).join(' · ');
  const bins = result.preview_mv ?? [];
  const extent = Math.max(0.1, ...bins.flat().map(Math.abs));
  const heightAt = (value: number) => 50 - (45 * value / extent);
  const outline = bins.map(([low, high], index) => `${index},${heightAt(high)} ${index},${heightAt(low)}`).join(' ');

  return <section className="ecg-review" aria-label="ECG lead review">
    <div className="ecg-review-header">
      <strong>{leads.length === 1 ? `Rhythm: ${rhythmName(result.rhythm)}` : `Rhythm agreement: ${summary}`}</strong>
      {expanded && <label className="ecg-hold"><input type="checkbox" checked={held}
        onChange={event => event.target.checked ? onHold() : onResume()} /> Hold recording</label>}
    </div>
    <div className="ecg-record">{filename} · {leads.length} {leads.length === 1 ? 'lead' : 'leads'}</div>
    {expanded && <>
      <div className="ecg-leads" role="group" aria-label="Select ECG lead">
        {leads.map(name => <button key={name} type="button" aria-pressed={name === active}
          onClick={() => { onHold(); select(name); }}>
          <strong>{name}</strong> {rhythmName(analysis.by_lead[name].rhythm)}
        </button>)}
      </div>
      <div className="ecg-values"><strong>Lead {active}: {rhythmName(result.rhythm)}</strong>
        {Object.entries({ PR: result.intervals_ms.pr, QRS: result.intervals_ms.qrs_duration, QT: result.intervals_ms.qt })
          .map(([name, value]) => <span key={name}>{name}: {value == null ? 'unavailable' : `${value} ms`}</span>)}
      </div>
      {bins.length ? <svg className="ecg-trace" role="img" aria-label={`Lead ${active} waveform preview`}
        viewBox={`0 0 ${bins.length} 100`} preserveAspectRatio="none">
        <path d={`M0 50 H${bins.length}`} stroke="#d5dadd" />
        <polyline points={outline} fill="none" stroke="#0071c5" strokeWidth="1" vectorEffect="non-scaling-stroke" />
      </svg> : <span>Waveform preview unavailable</span>}
    </>}
  </section>;
}