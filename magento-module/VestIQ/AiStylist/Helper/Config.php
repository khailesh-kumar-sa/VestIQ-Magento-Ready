<?php
declare(strict_types=1);

namespace VestIQ\AiStylist\Helper;

use Magento\Framework\App\Helper\AbstractHelper;
use Magento\Framework\App\Helper\Context;
use Magento\Framework\Encryption\EncryptorInterface;
use Magento\Store\Model\ScopeInterface;
use Magento\Store\Model\StoreManagerInterface;

class Config extends AbstractHelper
{
    private const XML_PREFIX = 'vestiq_aistylist/general/';

    public function __construct(
        Context $context,
        private readonly EncryptorInterface $encryptor,
        private readonly StoreManagerInterface $storeManager
    ) {
        parent::__construct($context);
    }

    public function isEnabled(?int $storeId = null): bool
    {
        return $this->scopeConfig->isSetFlag(
            self::XML_PREFIX . 'enabled',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
    }

    public function getServiceUrl(?int $storeId = null): string
    {
        $url = (string)$this->scopeConfig->getValue(
            self::XML_PREFIX . 'service_url',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
        return rtrim($url ?: 'http://127.0.0.1:8000', '/');
    }

    public function getSharedSecret(?int $storeId = null): string
    {
        $raw = (string)$this->scopeConfig->getValue(
            self::XML_PREFIX . 'shared_secret',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
        if ($raw === '') {
            return '';
        }
        $decrypted = $this->encryptor->decrypt($raw);
        return $decrypted !== '' ? $decrypted : $raw;
    }

    public function isAutoSyncEnabled(?int $storeId = null): bool
    {
        return $this->scopeConfig->isSetFlag(
            self::XML_PREFIX . 'auto_sync_on_save',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
    }

    public function isPdpButtonEnabled(?int $storeId = null): bool
    {
        return $this->scopeConfig->isSetFlag(
            self::XML_PREFIX . 'enable_pdp_button',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
    }

    public function isFloatingStylistEnabled(?int $storeId = null): bool
    {
        return $this->scopeConfig->isSetFlag(
            self::XML_PREFIX . 'enable_floating_stylist',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
    }

    public function getTimeoutSeconds(?int $storeId = null): int
    {
        $val = (int)$this->scopeConfig->getValue(
            self::XML_PREFIX . 'timeout_seconds',
            ScopeInterface::SCOPE_STORE,
            $storeId
        );
        return max(10, min(180, $val ?: 90));
    }

    public function getCurrentStoreCode(): string
    {
        try {
            return (string)$this->storeManager->getStore()->getCode();
        } catch (\Throwable) {
            return 'default';
        }
    }
}
