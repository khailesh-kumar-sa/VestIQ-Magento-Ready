<?php
declare(strict_types=1);

namespace VestIQ\AiStylist\Controller\Proxy;

use Magento\Customer\Model\Session as CustomerSession;
use Magento\Framework\App\Action\HttpDeleteActionInterface;
use Magento\Framework\App\Action\HttpGetActionInterface;
use Magento\Framework\App\Action\HttpPostActionInterface;
use Magento\Framework\App\Action\HttpPutActionInterface;
use Magento\Framework\App\CsrfAwareActionInterface;
use Magento\Framework\App\Request\InvalidRequestException;
use Magento\Framework\App\RequestInterface;
use Magento\Framework\Controller\Result\Raw;
use Magento\Framework\Controller\Result\RawFactory;
use VestIQ\AiStylist\Helper\Config;

/**
 * Storefront BFF Proxy forwarding Magento customer identity + shared secret
 * to the headless VESTIQ AI microservice without exposing credentials to JS.
 */
class Api implements
    HttpGetActionInterface,
    HttpPostActionInterface,
    HttpPutActionInterface,
    HttpDeleteActionInterface,
    CsrfAwareActionInterface
{
    public function __construct(
        private readonly RequestInterface $request,
        private readonly RawFactory $rawFactory,
        private readonly Config $config,
        private readonly CustomerSession $customerSession
    ) {
    }

    public function createCsrfValidationException(RequestInterface $request): ?InvalidRequestException
    {
        return null;
    }

    public function validateForCsrf(RequestInterface $request): ?bool
    {
        return true;
    }

    public function execute(): Raw
    {
        $result = $this->rawFactory->create();
        if (!$this->config->isEnabled()) {
            return $this->jsonError($result, 503, 'VESTIQ AI plugin is disabled.');
        }

        $path = (string)$this->request->getParam('path', '');
        if (!$this->isAllowedPath($path)) {
            return $this->jsonError($result, 400, 'Invalid VESTIQ API path.');
        }

        $targetUrl = $this->config->getServiceUrl() . $path;
        $method = strtoupper((string)$_SERVER['REQUEST_METHOD'] ?? 'GET');
        $headers = $this->buildIdentityHeaders();

        $ch = curl_init($targetUrl);
        curl_setopt_array($ch, [
            CURLOPT_CUSTOMREQUEST => $method,
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_HEADER => true,
            CURLOPT_TIMEOUT => $this->config->getTimeoutSeconds(),
            CURLOPT_CONNECTTIMEOUT => 10,
        ]);

        if (!empty($_FILES)) {
            $postFields = $_POST;
            foreach ($_FILES as $field => $fileInfo) {
                if (!empty($fileInfo['tmp_name']) && is_uploaded_file($fileInfo['tmp_name'])) {
                    $postFields[$field] = new \CURLFile(
                        $fileInfo['tmp_name'],
                        $fileInfo['type'] ?: 'application/octet-stream',
                        $fileInfo['name'] ?: 'upload.jpg'
                    );
                }
            }
            curl_setopt($ch, CURLOPT_POSTFIELDS, $postFields);
        } elseif (in_array($method, ['POST', 'PUT', 'PATCH'], true)) {
            $rawBody = (string)file_get_contents('php://input');
            $contentType = $_SERVER['CONTENT_TYPE'] ?? 'application/json';
            $headers[] = 'Content-Type: ' . $contentType;
            curl_setopt($ch, CURLOPT_POSTFIELDS, $rawBody);
        }

        curl_setopt($ch, CURLOPT_HTTPHEADER, $headers);
        $rawResponse = curl_exec($ch);
        if ($rawResponse === false) {
            $err = curl_error($ch);
            curl_close($ch);
            return $this->jsonError($result, 502, 'VESTIQ upstream unavailable: ' . $err);
        }

        $statusCode = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        $headerSize = (int)curl_getinfo($ch, CURLINFO_HEADER_SIZE);
        $respContentType = (string)curl_getinfo($ch, CURLINFO_CONTENT_TYPE);
        curl_close($ch);

        $body = substr($rawResponse, $headerSize);
        $result->setHttpResponseCode($statusCode ?: 200);
        if ($respContentType !== '') {
            $result->setHeader('Content-Type', $respContentType, true);
        }
        $result->setContents($body);
        return $result;
    }

    private function isAllowedPath(string $path): bool
    {
        return str_starts_with($path, '/api/') && !str_contains($path, '..') && !str_contains($path, '://');
    }

    private function buildIdentityHeaders(): array
    {
        if ($this->customerSession->isLoggedIn()) {
            $customer = $this->customerSession->getCustomer();
            $customerId = 'mg_' . $customer->getId();
            $email = (string)$customer->getEmail();
            $name = trim((string)$customer->getFirstname() . ' ' . (string)$customer->getLastname());
        } else {
            $guestId = substr(md5((string)$this->customerSession->getSessionId()), 0, 12);
            $customerId = 'guest_' . $guestId;
            $email = $customerId . '@guest.magento.local';
            $name = 'Magento Guest';
        }

        return [
            'X-VestIQ-Plugin-Key: ' . $this->config->getSharedSecret(),
            'X-Magento-Customer-Id: ' . $customerId,
            'X-Magento-Customer-Email: ' . $email,
            'X-Magento-Customer-Name: ' . ($name ?: 'Magento Shopper'),
            'X-Magento-Store-Code: ' . $this->config->getCurrentStoreCode(),
        ];
    }

    private function jsonError(Raw $result, int $code, string $message): Raw
    {
        $result->setHttpResponseCode($code);
        $result->setHeader('Content-Type', 'application/json', true);
        $result->setContents((string)json_encode(['detail' => $message]));
        return $result;
    }
}
