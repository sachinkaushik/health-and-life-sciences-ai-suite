// src/constants.ts
export const constants = {
  PROJECT_NAME: 'Health AI Suite',
  TITLE: 'Health & Life Sciences AI Suite',
  COPYRIGHT: '© 2026 Intel Corporation. All rights reserved.',
  VERSION: 'v1.0.0',
};

// Default: call the aggregator through the UI nginx reverse proxy.
// Override with VITE_API_BASE_URL at build time to point at an absolute URL.
export const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) || '/api';

export const WORKLOADS = [
  {
    id: 'rppg',
    name: 'rPPG',
    color: '#0071c5',
    description: 'Remote Photoplethysmography - Heart Rate & Respiratory Rate',
    dataKeys: ['HR', 'RR'] as const, // Expected vital keys
    hasWaveform: true,
  },
  {
    id: 'ai-ecg',
    name: 'AI-ECG',
    color: '#0071c5',
    description: 'ECG rhythm and waveform analysis by lead',
    dataKeys: ['lead', 'prediction', 'PR', 'QRS', 'QT', 'filename'] as const,
    hasWaveform: true,
  },
  {
    id: 'mdpnp',
    name: 'MD PnP',
    color: '#0071c5',
    description: 'Medical Device Plug-and-Play Integration',
    dataKeys: ['HR', 'RR', 'SpO2', 'CO2_ET', 'BP_DIA', 'BP_SYS'] as const, // Medical device vitals
    hasWaveform: true,
  },
  {
    id: '3d-pose',
    name: '3D Pose',
    color: '#0071c5',
    description: '3D Body Pose Estimation with joint tracking',
    dataKeys: ['activity'] as const, // Pose estimation keys
    hasWaveform: false,
  },
] as const;

export type WorkloadId = typeof WORKLOADS[number]['id'];

/** Card title. With the SDC device source the device vitals come from an SDC bedside monitor, not MD PnP. */
export function workloadDisplayName(id: string, name: string, deviceSource: string | null): string {
  return id === 'mdpnp' && deviceSource === 'sdc' ? 'Bedside Monitor' : name;
}

export function workloadDisplayDescription(id: string, description: string, deviceSource: string | null): string {
  return id === 'mdpnp' && deviceSource === 'sdc'
    ? 'Bedside vitals and waveforms over IEEE 11073 SDC'
    : description;
}

export const WORKLOAD_CONFIG = WORKLOADS.reduce((acc, w) => {
  acc[w.id] = w;
  return acc;
}, {} as Record<WorkloadId, typeof WORKLOADS[number]>);

export const WORKLOAD_INFO = [
  {
    id: 'rppg',
    name: 'rPPG',
    fullName: 'Remote Photoplethysmography',
    description: 'Non-contact heart rate and vital signs monitoring using standard RGB cameras. Detects blood flow through subtle skin color changes.',
    metrics: ['Heart Rate (BPM)', 'Respiratory Rate (RR)'],
    medicalTerms: [
      { term: 'rPPG', full: 'Remote Photoplethysmography' },
      { term: 'HR', full: 'Heart Rate' },
      { term: 'RR', full: 'Respiratory Rate' },
    ]
  },
  {
    id: 'ai-ecg',
    name: 'AI-ECG',
    fullName: 'Artificial Intelligence Enhanced Electrocardiogram',
    description: 'Automated ECG signal analysis with AI-powered arrhythmia detection. Provides real-time cardiac rhythm monitoring and classification.',
    metrics: ['ECG Waveform', 'Rhythm Classification', 'PR, QRS and QT Intervals'],
    medicalTerms: [
      { term: 'ECG/EKG', full: 'Electrocardiogram' },
      { term: 'AI-ECG', full: 'AI-Enhanced ECG' },
      { term: 'P-wave', full: 'Atrial Depolarization' },
      { term: 'QRS Complex', full: 'Ventricular Depolarization' },
      { term: 'T-wave', full: 'Ventricular Repolarization' },
      { term: 'HRV', full: 'Heart Rate Variability' }
    ]
  },
  {
    id: 'mdpnp',
    name: 'MD PnP',
    fullName: 'Medical Device Plug-and-Play',
    description: 'Interoperable medical device integration enabling seamless connection between diverse medical equipment and monitoring systems.',
    metrics: ['Blood Pressure (BP)', 'End-Tidal CO2 (ETCO2)', 'Multi-parameter Monitoring'],
    medicalTerms: [
      { term: 'MD PnP', full: 'Medical Device Plug-and-Play' },
      { term: 'BP', full: 'Blood Pressure' },
      { term: 'BP_SYS', full: 'Systolic Blood Pressure' },
      { term: 'BP_DIA', full: 'Diastolic Blood Pressure' },
      { term: 'CO2_ET/ETCO2', full: 'End-Tidal Carbon Dioxide' },
      { term: 'mmHg', full: 'Millimeters of Mercury' },
      { term: 'SpO2', full: 'Peripheral Oxygen Saturation' },
      { term: 'Capnography', full: 'CO2 Monitoring' }
    ]
  },
  {
    id: '3d-pose',
    name: '3D Pose',
    fullName: '3D Human Pose Estimation',
    description: 'Real-time patient posture and movement tracking. Monitors fall risk, gait analysis, and activity levels using computer vision.',
    metrics: ['Skeletal Joint Tracking', 'Fall Detection', 'Activity Recognition'],
    medicalTerms: [
      { term: '3D Pose', full: '3D Human Pose Estimation' },
      { term: 'Gait Analysis', full: 'Gait Pattern Assessment' },
      { term: 'ADL', full: 'Activities of Daily Living' },
      { term: 'ROM', full: 'Range of Motion' },
      { term: 'Fall Risk', full: 'Fall Risk Assessment' },
      { term: 'Skeletal Tracking', full: 'Joint Position Tracking' }
    ]
  }
];


export const MEDICAL_UNITS = [
  { unit: 'bpm', fullForm: 'Beats Per Minute', usage: 'Heart rate measurement' },
  { unit: 'rpm', fullForm: 'Respirations Per Minute', usage: 'Respiratory rate measurement' },
  { unit: 'mmHg', fullForm: 'Millimeters of Mercury', usage: 'Blood pressure and CO2 measurement' },
  { unit: '%', fullForm: 'Percentage', usage: 'Oxygen saturation (SpO2)' },
  { unit: 'Hz', fullForm: 'Hertz (cycles per second)', usage: 'Waveform sampling frequency' }
];

export const ECG_CLASSIFICATIONS = [
  { code: 'sinus', name: 'Sinus Rhythm', description: 'Rhythm originating from the sinus node' },
  { code: 'afib', name: 'Atrial Fibrillation', description: 'Irregular atrial rhythm' },
  { code: 'avb', name: 'Atrioventricular Block', description: 'Impaired conduction from atria to ventricles' },
  { code: 'bbb', name: 'Bundle Branch Block', description: 'Delayed conduction through a bundle branch' },
  { code: 'paced', name: 'Paced Rhythm', description: 'Model label for pacing' },
  { code: 'ventricular', name: 'Ventricular Rhythm', description: 'Rhythm arising from the ventricles' }
];