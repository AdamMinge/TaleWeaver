import taleweaver_client
import taleweaver_engine
import taleweaver_protocol
import taleweaver_server


def test_packages_share_one_version() -> None:
    versions = {
        m.__version__
        for m in (taleweaver_protocol, taleweaver_engine, taleweaver_server, taleweaver_client)
    }
    assert versions == {"0.1.0"}
