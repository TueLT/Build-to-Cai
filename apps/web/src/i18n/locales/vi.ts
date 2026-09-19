export const vi = {
  common: {
    platform: 'cAI Platform',
    search: 'Tìm kiếm…',
    searchKbd: 'Ctrl K',
    activePersona: 'Nhân vật hoạt động',
    switchPersona: 'Chuyển nhân vật',
    rbac: 'RBAC',
    notifications: 'Thông báo',
    toggleTheme: 'Đổi giao diện',
    switchToDark: 'Chuyển sang giao diện Tối',
    switchToLight: 'Chuyển sang giao diện Sáng',
    collapseInspector: 'Thu gọn thanh chi tiết',
    expandInspector: 'Mở rộng thanh chi tiết',
    toggleInspector: 'Bật/tắt thanh chi tiết',
    language: 'Ngôn ngữ',
    switchLanguage: 'Chuyển sang tiếng Anh',
    currentLanguage: 'Tiếng Việt',
  },
  nav: {
    workspace: 'Không gian làm việc',
    tasks: 'Nhiệm vụ / Công việc',
    agents: 'Tác tử & Mẫu đội ngũ',
    studio: 'Agent Studio',
    tools: 'Công cụ & Nguồn tri thức',
    settings: 'Cài đặt & Quyền truy cập',
  },
  topbar: {
    titles: {
      workspace: 'Không gian làm việc',
      conversation: 'Hội thoại Tác tử & Không gian trực tiếp',
      tasks: 'Nhiệm vụ / Công việc',
      agents: 'Tác tử & Mẫu đội ngũ',
      studio: 'Agent Studio',
      tools: 'Công cụ & Nguồn tri thức',
      settings: 'Cài đặt & Quyền truy cập',
    },
  },
  health: {
    checking: 'Đang kiểm tra API…',
    ready: 'API sẵn sàng',
    failed: 'Không kết nối được API',
    retry: 'Thử lại',
    systemStatus: 'Trạng thái hệ thống',
  },
  conversation: {
    placeholder: 'Hỏi bất kỳ điều gì hoặc yêu cầu phân tích số liệu (ví dụ: "Cho tôi xem biểu đồ doanh số")…',
    send: 'Gửi',
  },
};

export interface Translations {
  common: {
    platform: string;
    search: string;
    searchKbd: string;
    activePersona: string;
    switchPersona: string;
    rbac?: string;
    notifications: string;
    toggleTheme: string;
    switchToDark: string;
    switchToLight: string;
    collapseInspector: string;
    expandInspector: string;
    toggleInspector: string;
    language: string;
    switchLanguage: string;
    currentLanguage: string;
  };
  nav: {
    workspace: string;
    tasks: string;
    agents: string;
    studio: string;
    tools: string;
    settings: string;
  };
  topbar: {
    titles: {
      workspace: string;
      conversation?: string;
      tasks: string;
      agents: string;
      studio: string;
      tools: string;
      settings: string;
    };
  };
  health: {
    checking: string;
    ready: string;
    failed: string;
    retry: string;
    systemStatus: string;
  };
  conversation?: {
    placeholder: string;
    send: string;
  };
}
