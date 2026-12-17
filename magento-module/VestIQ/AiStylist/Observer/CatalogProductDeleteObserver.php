<?php
declare(strict_types=1);

namespace VestIQ\AiStylist\Observer;

use Magento\Catalog\Model\Product;
use Magento\Framework\Event\Observer;
use Magento\Framework\Event\ObserverInterface;
use VestIQ\AiStylist\Helper\Config;
use VestIQ\AiStylist\Service\VestIqClient;

class CatalogProductDeleteObserver implements ObserverInterface
{
    public function __construct(
        private readonly Config $config,
        private readonly VestIqClient $client
    ) {
    }

    public function execute(Observer $observer): void
    {
        if (!$this->config->isEnabled() || !$this->config->isAutoSyncEnabled()) {
            return;
        }
        $product = $observer->getEvent()->getProduct();
        if ($product instanceof Product && $product->getSku()) {
            $this->client->deleteProductBySku((string)$product->getSku());
        }
    }
}
