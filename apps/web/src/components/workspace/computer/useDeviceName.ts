import { listComputerDevices } from '../../../api/client';
import { useApiResource } from '../../../api/useApiResource';

/** Tên máy của người dùng mà phiên/bước chạy trên đó (danh sách máy dùng chung cache với Cài đặt và chip ô nhập). */
export function useDeviceName(deviceId: string | null | undefined, devUser: string): string {
  const devices = useApiResource((signal) => (deviceId ? listComputerDevices({ devUser, signal }) : Promise.resolve(null)),
    [deviceId, devUser], undefined, deviceId ? `computer:devices:${devUser}` : undefined);
  return devices.data?.items.find((item) => item.device_id === deviceId)?.name ?? '';
}
