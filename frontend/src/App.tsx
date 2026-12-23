import { AppShell } from "./components/layout/AppShell";
import { AppProvider } from "./context/AppContext";
import { useApp } from "./context/useApp";
import { CalculatorPage } from "./pages/CalculatorPage";
import { HoldingsPage } from "./pages/HoldingsPage";

function AppContent() {
  const { activeTab } = useApp();

  return (
    <AppShell>
      {activeTab === "calculator" ? <CalculatorPage /> : <HoldingsPage />}
    </AppShell>
  );
}

export function App() {
  return (
    <AppProvider>
      <AppContent />
    </AppProvider>
  );
}

export default App;
