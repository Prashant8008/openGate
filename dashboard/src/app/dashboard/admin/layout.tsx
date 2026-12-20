import { requireAdmin } from "@/lib/admin";
import { AdminTabs } from "./admin-tabs";

export default async function AdminLayout({ children }: LayoutProps<"/dashboard/admin">) {
  await requireAdmin();
  return (
    <>
      <AdminTabs />
      {children}
    </>
  );
}
