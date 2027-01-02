import { create } from 'zustand';
import { api } from '@/lib/api';
import type { CompetitionType, TrackSummary } from '@/types/api';

interface WorkspaceState {
  competition: CompetitionType;
  trackCode: string;
  tracks: TrackSummary[];
  tracksLoaded: boolean;
  activeAssessmentLocked: boolean;
  loadTracks: (preferredTrack?: string | null) => Promise<TrackSummary[]>;
  setCompetition: (comp: CompetitionType) => void;
  setTrackCode: (code: string) => void;
  setActiveAssessmentLocked: (locked: boolean) => void;
}

const savedTrack =
  typeof window !== 'undefined'
    ? window.localStorage.getItem('smart-learning-track') || ''
    : '';
const savedComp: CompetitionType =
  typeof window !== 'undefined' &&
  window.localStorage.getItem('smart-learning-comp') === 'llm'
    ? 'llm'
    : 'oi';

export const useWorkspaceStore = create<WorkspaceState>((set, get) => ({
  competition: savedComp,
  trackCode: savedTrack,
  tracks: [],
  tracksLoaded: false,
  activeAssessmentLocked: false,

  setActiveAssessmentLocked: (locked) => set({ activeAssessmentLocked: locked }),

  loadTracks: async (preferredTrack) => {
    const tracks = await api.getTracks();
    const state = get();
    const desired =
      preferredTrack ||
      state.trackCode ||
      tracks.find((t) => t.code === 'oi_csp_j')?.code ||
      tracks[0]?.code ||
      '';
    const matched = tracks.find((t) => t.code === desired) || tracks[0];
    const nextTrackCode = matched?.code || '';
    const nextComp = matched?.competition || state.competition;

    if (typeof window !== 'undefined' && nextTrackCode) {
      window.localStorage.setItem('smart-learning-track', nextTrackCode);
      window.localStorage.setItem('smart-learning-comp', nextComp);
    }

    set({
      tracks,
      tracksLoaded: true,
      trackCode: nextTrackCode,
      competition: nextComp,
    });
    return tracks;
  },

  setCompetition: (comp) => {
    const { tracks, trackCode } = get();
    const currentInComp = tracks.find(
      (t) => t.code === trackCode && t.competition === comp
    );
    const nextTrack =
      currentInComp?.code ||
      tracks.find((t) => t.competition === comp)?.code ||
      trackCode;

    if (typeof window !== 'undefined') {
      window.localStorage.setItem('smart-learning-comp', comp);
      if (nextTrack) window.localStorage.setItem('smart-learning-track', nextTrack);
    }
    set({ competition: comp, trackCode: nextTrack });
  },

  setTrackCode: (code) => {
    const { tracks } = get();
    const found = tracks.find((t) => t.code === code);
    const comp = found?.competition || get().competition;
    if (typeof window !== 'undefined') {
      window.localStorage.setItem('smart-learning-track', code);
      window.localStorage.setItem('smart-learning-comp', comp);
    }
    set({ trackCode: code, competition: comp });
  },
}));
