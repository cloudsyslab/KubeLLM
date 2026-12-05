import { lazy, Suspense } from "react";
import { api } from "@/api/client";
import { StageFallback } from "../OptionsRoom";

const LiveJobsFeed = lazy(() => import("./LiveJobsFeed"));
const DemoJobsFeed = lazy(() => import("./JobsFeed"));

export default function JobsRoute() {
  const Feed = api.isLive ? LiveJobsFeed : DemoJobsFeed;
  return <Suspense fallback={<StageFallback />}><Feed /></Suspense>;
}
