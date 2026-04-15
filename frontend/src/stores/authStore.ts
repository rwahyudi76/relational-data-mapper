import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import type { User } from '@/types/user';
import type { LoginRequest, RegisterRequest, TokenPair } from '@/types/api';
import api, { setStoredTokens, clearStoredTokens } from '@/lib/api';

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;

  login: (credentials: LoginRequest) => Promise<void>;
  register: (data: RegisterRequest) => Promise<void>;
  logout: () => void;
  fetchUser: () => Promise<void>;
  clearError: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      isAuthenticated: false,
      isLoading: false,
      error: null,

      login: async (credentials: LoginRequest) => {
        set({ isLoading: true, error: null });
        try {
          const { data: tokens } = await api.post<TokenPair>('/auth/login', credentials);
          setStoredTokens(tokens);
          const { data: user } = await api.get<User>('/auth/me');
          set({ user, isAuthenticated: true, isLoading: false });
        } catch (err) {
          const message =
            err instanceof Error ? err.message : 'Login failed. Please check your credentials.';
          set({ error: message, isLoading: false });
          throw err;
        }
      },

      register: async (data: RegisterRequest) => {
        set({ isLoading: true, error: null });
        try {
          const { data: tokens } = await api.post<TokenPair>('/auth/register', data);
          setStoredTokens(tokens);
          const { data: user } = await api.get<User>('/auth/me');
          set({ user, isAuthenticated: true, isLoading: false });
        } catch (err) {
          const message =
            err instanceof Error ? err.message : 'Registration failed. Please try again.';
          set({ error: message, isLoading: false });
          throw err;
        }
      },

      logout: () => {
        clearStoredTokens();
        set({ user: null, isAuthenticated: false, error: null });
        if (typeof window !== 'undefined') {
          window.location.href = '/login';
        }
      },

      fetchUser: async () => {
        set({ isLoading: true });
        try {
          const { data: user } = await api.get<User>('/auth/me');
          set({ user, isAuthenticated: true, isLoading: false });
        } catch {
          set({ user: null, isAuthenticated: false, isLoading: false });
          clearStoredTokens();
        }
      },

      clearError: () => set({ error: null }),
    }),
    {
      name: 'rdm-auth',
      storage: createJSONStorage(() =>
        typeof window !== 'undefined' ? localStorage : {
          getItem: () => null,
          setItem: () => {},
          removeItem: () => {},
        },
      ),
      partialize: (state) => ({
        user: state.user,
        isAuthenticated: state.isAuthenticated,
      }),
    },
  ),
);
