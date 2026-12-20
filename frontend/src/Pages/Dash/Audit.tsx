import { Col } from "react-bootstrap";
import { Outlet } from "react-router";
import PageErrorBoundary from "../../Components/Helpers/PageErrorBoundary";

// Global dashboards have no selected corporation or account.
const DashAudit = () => {
  return (
    <Col>
      <PageErrorBoundary>
        <Outlet />
      </PageErrorBoundary>
    </Col>
  );
};

export default DashAudit;
