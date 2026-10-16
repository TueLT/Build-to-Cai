// Tách khỏi AdminView để màn sửa Template (nằm trong tab Template của Quản trị) không import vòng với AdminView.
/** Action khai được theo role, kèm tiền tố resource hợp lệ (ảnh của `template.validate`; server vẫn kiểm lại). */
export const ROLE_ACTIONS: Record<string, string[]> = {
  'agent.execute': ['agent'], 'agent.read': ['agent'], 'agent.configure': ['agent'],
  'task.read': ['agent'], 'memory.read': ['agent'], 'memory.write': ['agent'],
  'task.create': ['role'], 'notification.create': ['role'],
  'knowledge.retrieve': ['corpus'], 'source.read': ['corpus', 'tool'],
  'admin.view': ['org'], 'agent.create': ['org'], 'connector.manage': ['org'], 'role.manage': ['org'],
  'template.propose': ['org'],
  // Spec 065: ticket của platform (tạo / xử lý), cấp trên org.
  'ticket.create': ['org'], 'ticket.manage': ['org'],
  // Spec 087 §6: mở và quản lý space (org con), cấp trên org gốc.
  'space.manage': ['org'],
};
