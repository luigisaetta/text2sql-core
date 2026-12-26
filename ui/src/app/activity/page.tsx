import { redirect } from "next/navigation";

/** The old Activity page: its requests are now in the Requests page of the console. */
export default function ActivityPage() {
  redirect("/admin/requests");
}
