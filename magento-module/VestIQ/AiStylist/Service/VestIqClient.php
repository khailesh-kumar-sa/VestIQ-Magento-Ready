<?php
declare(strict_types=1);

namespace VestIQ\AiStylist\Service;

use Magento\Catalog\Api\CategoryRepositoryInterface;
use Magento\Catalog\Model\Product;
use Magento\CatalogInventory\Api\StockRegistryInterface;
use Magento\ConfigurableProduct\Model\Product\Type\Configurable;
use Magento\Framework\App\ResourceConnection;
use Magento\Framework\UrlInterface;
use Magento\Store\Model\StoreManagerInterface;
use Psr\Log\LoggerInterface;
use VestIQ\AiStylist\Helper\Config;

class VestIqClient
{
    public function __construct(
        private readonly Config $config,
        private readonly StoreManagerInterface $storeManager,
        private readonly StockRegistryInterface $stockRegistry,
        private readonly CategoryRepositoryInterface $categoryRepository,
        private readonly Configurable $configurableType,
        private readonly ResourceConnection $resourceConnection,
        private readonly LoggerInterface $logger
    ) {
    }

    public function buildProductPayload(Product $product): array
    {
        $store = $this->storeManager->getStore($product->getStoreId() ?: null);
        $mediaBase = rtrim((string)$store->getBaseUrl(UrlInterface::URL_TYPE_MEDIA), '/');
        $image = (string)$product->getImage();
        $imageUrl = ($image && $image !== 'no_selection')
            ? $mediaBase . '/catalog/product/' . ltrim($image, '/')
            : '';

        $categoryNames = [];
        foreach ((array)$product->getCategoryIds() as $catId) {
            try {
                $cat = $this->categoryRepository->get((int)$catId, (int)$store->getId());
                if ($cat->getName()) {
                    $categoryNames[] = (string)$cat->getName();
                }
            } catch (\Throwable) {
                // Skip inaccessible categories
            }
        }

        $sizes = $this->extractSizes($product);
        $inStock = true;
        try {
            $stockItem = $this->stockRegistry->getStockItem($product->getId());
            $inStock = (bool)$stockItem->getIsInStock();
        } catch (\Throwable) {
            $inStock = (int)$product->getStatus() === 1;
        }

        return [
            'sku' => (string)$product->getSku(),
            'entity_id' => (int)$product->getId(),
            'name' => (string)$product->getName(),
            'description' => strip_tags((string)($product->getShortDescription() ?: $product->getDescription() ?: $product->getName())),
            'price' => (float)$product->getFinalPrice() ?: (float)$product->getPrice(),
            'category' => $categoryNames[0] ?? 'Apparel',
            'subcategory' => $categoryNames[1] ?? '',
            'color' => $this->readAttributeText($product, ['color', 'colour'], 'Neutral'),
            'fabric' => $this->readAttributeText($product, ['material', 'fabric'], 'Premium Blend'),
            'style' => $this->readAttributeText($product, ['style', 'pattern'], 'Contemporary'),
            'occasion' => $this->readAttributeText($product, ['occasion'], 'Casual'),
            'target_gender' => strtolower($this->readAttributeText($product, ['gender', 'target_gender', 'department'], '')),
            'garment_type' => strtolower($this->readAttributeText($product, ['garment_type'], '')),
            'available_sizes' => $sizes ?: ['S', 'M', 'L', 'XL'],
            'image_url' => $imageUrl,
            'is_available' => $inStock && ((int)$product->getStatus() === 1),
        ];
    }

    public function syncProduct(Product $product): bool
    {
        $payload = $this->buildProductPayload($product);
        return $this->pushProducts([$payload], 'save', (string)$product->getSku());
    }

    public function pushProducts(array $products, string $eventType = 'sync', ?string $sku = null): bool
    {
        if (!$this->config->isEnabled() || empty($products)) {
            return false;
        }

        $body = json_encode(['products' => array_values($products)], JSON_UNESCAPED_SLASHES);
        $url = $this->config->getServiceUrl() . '/api/plugin/magento/webhook/product-save';
        [$code, $resp, $err] = $this->request('POST', $url, $body, 'application/json');

        $ok = $code >= 200 && $code < 300;
        $this->writeAuditLog($sku ?: ('batch:' . count($products)), $eventType, $ok ? 'synced' : 'failed', $ok ? (string)$resp : ($err ?: "HTTP $code: $resp"));
        if (!$ok) {
            $this->logger->warning('[VESTIQ] Failed syncing product batch', ['code' => $code, 'error' => $err, 'body' => $resp]);
        }
        return $ok;
    }

    public function deleteProductBySku(string $sku): bool
    {
        if (!$this->config->isEnabled() || $sku === '') {
            return false;
        }

        $url = $this->config->getServiceUrl() . '/api/plugin/magento/webhook/product-delete/' . rawurlencode($sku);
        [$code, $resp, $err] = $this->request('DELETE', $url);

        $ok = $code >= 200 && $code < 300;
        $this->writeAuditLog($sku, 'delete', $ok ? 'deleted' : 'failed', $ok ? (string)$resp : ($err ?: "HTTP $code: $resp"));
        return $ok;
    }

    private function extractSizes(Product $product): array
    {
        $sizes = [];
        if ($product->getTypeId() === Configurable::TYPE_CODE) {
            try {
                foreach ($this->configurableType->getUsedProducts($product) as $child) {
                    $label = $this->readAttributeText($child, ['size'], '');
                    if ($label !== '' && !in_array($label, $sizes, true)) {
                        $sizes[] = $label;
                    }
                }
            } catch (\Throwable) {
                // Fall back to direct attribute check
            }
        }
        if (empty($sizes)) {
            $direct = $this->readAttributeText($product, ['size'], '');
            if ($direct !== '') {
                $sizes = array_values(array_filter(array_map('trim', explode(',', $direct))));
            }
        }
        return $sizes;
    }

    private function readAttributeText(Product $product, array $codes, string $fallback): string
    {
        foreach ($codes as $code) {
            if ($product->hasData($code) && $product->getData($code) !== null && $product->getData($code) !== '') {
                $text = $product->getAttributeText($code);
                if (is_array($text)) {
                    $joined = implode(', ', array_filter($text));
                    if ($joined !== '') {
                        return $joined;
                    }
                } elseif (is_string($text) && $text !== '') {
                    return $text;
                }
                $raw = $product->getData($code);
                if (is_scalar($raw) && (string)$raw !== '') {
                    return (string)$raw;
                }
            }
        }
        return $fallback;
    }

    private function request(string $method, string $url, ?string $body = null, ?string $contentType = null): array
    {
        $ch = curl_init($url);
        $headers = [
            'Accept: application/json',
            'X-VestIQ-Plugin-Key: ' . $this->config->getSharedSecret(),
            'X-Magento-Store-Code: ' . $this->config->getCurrentStoreCode(),
        ];
        if ($contentType !== null) {
            $headers[] = 'Content-Type: ' . $contentType;
        }
        curl_setopt_array($ch, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_HTTPHEADER => $headers,
            CURLOPT_TIMEOUT => $this->config->getTimeoutSeconds(),
            CURLOPT_CONNECTTIMEOUT => 10,
        ]);
        if ($body !== null) {
            curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
        }
        $resp = curl_exec($ch);
        $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        $err = curl_error($ch) ?: null;
        curl_close($ch);
        return [$code, $resp === false ? '' : (string)$resp, $err];
    }

    private function writeAuditLog(string $sku, string $eventType, string $status, string $detail): void
    {
        try {
            $conn = $this->resourceConnection->getConnection();
            $table = $this->resourceConnection->getTableName('vestiq_sync_log');
            $conn->insert($table, [
                'sku' => substr($sku, 0, 64),
                'event_type' => substr($eventType, 0, 48),
                'status' => substr($status, 0, 24),
                'detail' => substr($detail, 0, 1000),
            ]);
        } catch (\Throwable) {
            // Do not interrupt checkout/admin save if table hasn't been migrated yet
        }
    }
}
