import Capacitor

final class NOVAViewController: CAPBridgeViewController {
    override func capacitorDidLoad() {
        super.capacitorDidLoad()
        bridge?.registerPluginInstance(NOVAMTLSPlugin())
    }
}
