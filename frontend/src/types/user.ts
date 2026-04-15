export interface User {
  id: string;
  email: string;
  name: string;
  avatar_url: string | null;
  role: UserRole;
  created_at: string;
  updated_at: string;
}

export type UserRole = 'owner' | 'admin' | 'editor' | 'viewer';

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  owner_id: string;
  created_at: string;
  updated_at: string;
  member_count: number;
}

export interface WorkspaceMember {
  user_id: string;
  workspace_id: string;
  role: UserRole;
  user: User;
  joined_at: string;
}
