<?php
declare(strict_types=1);

namespace VestIQ\AiStylist\Block;

use Magento\Catalog\Model\Product;
use Magento\Customer\Model\Session as CustomerSession;
use Magento\Framework\Registry;
use Magento\Framework\View\Element\Template;
use Magento\Framework\View\Element\Template\Context;
use VestIQ\AiStylist\Helper\Config;
use VestIQ\AiStylist\Service\VestIqClient;

class StylistWidget extends Template
{
    public function __construct(
        Context $context,
        private readonly Config $config,
        private readonly Registry $registry,
        private readonly CustomerSession $customerSession,
        private readonly VestIqClient $client,
        array $data = []
    ) {
        parent::__construct($context, $data);
    }

    public function isPluginEnabled(): bool
    {
        return $this->config->isEnabled();
    }

    public function isPdpButtonEnabled(): bool
    {
        return (bool)$this->getData('pdp_mode') && $this->config->isPdpButtonEnabled();
    }

    public function isFloatingEnabled(): bool
    {
        return !(bool)$this->getData('pdp_mode') && $this->config->isFloatingStylistEnabled();
    }

    public function getServiceUrl(): string
    {
        return $this->config->getServiceUrl();
    }

    public function getProxyUrl(): string
    {
        return $this->getUrl('vestiq/proxy/api');
    }

    public function getWidgetScriptUrl(): string
    {
        return $this->getServiceUrl() . '/plugin/vestiq-widget.js';
    }

    public function getWidgetStyleUrl(): string
    {
        return $this->getServiceUrl() . '/plugin/vestiq-widget.css';
    }

    public function getCurrentProductContext(): ?array
    {
        $product = $this->registry->registry('current_product');
        if ($product instanceof Product && $product->getSku()) {
            return $this->client->buildProductPayload($product);
        }
        return null;
    }

    public function getCustomerContext(): array
    {
        if ($this->customerSession->isLoggedIn()) {
            $customer = $this->customerSession->getCustomer();
            return [
                'id' => 'mg_' . $customer->getId(),
                'email' => (string)$customer->getEmail(),
                'name' => trim((string)$customer->getFirstname() . ' ' . (string)$customer->getLastname()),
                'loggedIn' => true,
            ];
        }
        return [
            'id' => 'guest_' . substr(md5((string)$this->customerSession->getSessionId()), 0, 12),
            'email' => '',
            'name' => 'Storefront Guest',
            'loggedIn' => false,
        ];
    }

    public function getWidgetConfigJson(): string
    {
        return (string)json_encode([
            'proxyUrl' => $this->getProxyUrl(),
            'serviceUrl' => $this->getServiceUrl(),
            'storeCode' => $this->config->getCurrentStoreCode(),
            'customer' => $this->getCustomerContext(),
            'product' => $this->getCurrentProductContext(),
            'mode' => $this->isPdpButtonEnabled() ? 'pdp' : 'floating',
        ], JSON_UNESCAPED_SLASHES);
    }
}
